# cython: language_level=3, embedsignature=True
# Copyright (C) 2018-present Jesus Lara
#
# file: sqlserver.pyx
"""
MS SQL Server Parser.

Build SQL-Queries for MS SQL Server, validation and parsing.
"""
from datamodel.typedefs import SafeDict
from ..types.validators import Entity, field_components
from .filter_values import base_key, has_between_prefix, is_canonical_between, is_comparison_dict
from .partial_matching import (
    build_like_pattern, like_escape_bang, mssql_like_literal, validate_partial_match_dict,
)
from ..exceptions import EmptySentence, ParserError
from .sql cimport SQLParser

# Try to import Rust extension for accelerated parsing
try:
    from querysource.qs_parsers import _qs_parsers as _rs
    HAS_RUST = True
except ImportError:
    HAS_RUST = False


cdef str mssql_partial_match_condition(str col, object entry, str operand):
    """Render one partial-matching operator for SQL Server (FEAT-180, spec §2).

    Raises:
        ParserError: for regex operators (PostgreSQL only).
    """
    cdef str like
    cdef str lit
    cdef str esc
    if entry.kind == 'regex':
        raise ParserError(f"{entry.name} on '{col}': regex operators are not supported by this query parser")
    like = 'NOT LIKE' if entry.negated else 'LIKE'
    lit = mssql_like_literal(build_like_pattern(entry, operand, escaper=like_escape_bang))
    esc = " ESCAPE '!'" if entry.escape else ""
    if entry.insensitive:
        return f"LOWER({col}) {like} LOWER({lit}){esc}"
    return f"{col} {like} {lit}{esc}"


cdef str mssql_comparison_operand(object value):
    """Render a comparison operand: numbers bare, booleans as 1/0, the rest quoted."""
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value == value and value not in (float('inf'), float('-inf')):
            return str(value)
        return Entity.quoteString(str(value))
    return Entity.quoteString(str(value))


cdef class msSQLParser(SQLParser):
    """MS SQL Server Parser."""

    def __init__(self, *args, bint is_procedure=False, **kwargs):
        self._procedure = is_procedure
        super(msSQLParser, self).__init__(*args, **kwargs)
        self.schema_based = True
        self.schema = 'dbo'
        self._base_sql = 'SELECT {limit} {fields} FROM {tablename} {filter} {grouping} {offset} {limit}'
        self.tablename = '{schema}.{table}'

    async def process_fields(self, sql):
        """Process fields with MS SQL Server TOP syntax."""
        cdef str _sql = sql

        # adding option if not exists:
        # TOP gets its own slot: a slug may carry a trailing `{limit}` too.
        if '{fields}' in self.query_raw:
            _sql = _sql.replace('SELECT {fields} FROM', 'SELECT {mssql_top} {fields} FROM')
        else:
            _sql = _sql.replace('SELECT * FROM', 'SELECT {mssql_top} {fields} FROM')
        _sql = _sql.replace('SELECT {limit} ', 'SELECT {mssql_top} ')
        # verify FIELDS:
        if isinstance(self.fields, list) and len(self.fields) > 0:
            fields = ', '.join(self.fields)
            _sql = _sql.format_map(SafeDict(fields=fields))
        elif isinstance(self.fields, str) and self.fields:
            fields = ', '.join(self.fields.split(','))
            _sql = _sql.format_map(SafeDict(fields=fields))
        else:
            _sql = _sql.format_map(SafeDict(fields='*'))
        return _sql

    async def limiting(self, sql, limit=None, offset=None):
        """MS SQL Server uses TOP N instead of LIMIT."""
        cdef str _sql = sql

        if self._procedure is True:
            return _sql
        top = f"TOP {limit}" if limit else ''
        return _sql.format_map(SafeDict(mssql_top=top, limit=''))

    async def filter_conditions(self, sql):
        """WHERE conditions (rayon-parallel Rust fast-path)."""
        if self._procedure is True:
            return sql
        if HAS_RUST and self.filter and isinstance(self.filter, dict):
            try:
                cond_def = self.cond_definition if self.cond_definition else {}
                return _rs.mssql_filter_conditions(sql, self.filter, cond_def)
            except Exception as exc:
                self.logger.warning(
                    "Rust mssql_filter_conditions failed, falling back to Cython: %s", exc
                )
        return await self._filter_conditions_cy(sql)

    async def _filter_conditions_cy(self, sql):
        """Cython fallback for filter_conditions."""
        cdef str _sql = sql
        cdef str key
        cdef str name
        cdef str end
        cdef str _format
        cdef str _and
        cdef str _filter
        cdef str val
        cdef str fval
        cdef list where_cond

        if self.filter:
            where_cond = []
            for key, value in self.filter.items():
                # SECURITY (FEAT-103): Validate key as a safe SQL identifier.
                try:
                    if isinstance(int(key), (int, float)):
                        key = f'"{key}"'
                    else:
                        stripped = key.rstrip('|!~#@:')
                        if not all(c.isalnum() or c == '_' or c == '.' for c in stripped):
                            continue
                except (ValueError, TypeError):
                    stripped = key.rstrip('|!~#@:')
                    if not all(c.isalnum() or c == '_' or c == '.' for c in stripped):
                        continue
                _format = None
                _, name, end = field_components(key)[0]
                if base_key(key) in self.cond_definition:
                    _format = self.cond_definition[base_key(key)]
                # if format is not defined, need to be determined
                if isinstance(value, dict):
                    entry = validate_partial_match_dict(
                        key, value, supports_regex=self.supports_regex_filter
                    )
                    if entry is not None:
                        where_cond.append(
                            mssql_partial_match_condition(base_key(key), entry, next(iter(value.values())))
                        )
                        continue
                    if is_comparison_dict(value):
                        parts = [
                            f"{base_key(key)} {op} {mssql_comparison_operand(v)}"
                            for op, v in value.items()
                        ]
                        where_cond.append(parts[0] if len(parts) == 1 else '(' + ' AND '.join(parts) + ')')
                        continue
                    # other dicts keep today's fallthrough (final else branch)
                if isinstance(value, list):
                    # is a list of values
                    val = ','.join(["{}".format(Entity.quoteString(v)) for v in value])  # pylint: disable=C0209
                    # check for operator
                    if end == '!':
                        where_cond.append(
                            f"{name} NOT IN ({val})"
                        )
                    else:
                        if _format == 'date':
                            # SECURITY: Escape BETWEEN boundary values
                            safe_v0 = str(value[0]).replace("'", "''")
                            safe_v1 = str(value[1]).replace("'", "''")
                            where_cond.append(
                                f"{key} BETWEEN '{safe_v0}' AND '{safe_v1}'"
                            )
                        else:
                            where_cond.append(
                                f"{key} IN ({val})"
                            )
                elif isinstance(value, (str, int)):
                    str_value = str(value)
                    if has_between_prefix(str_value):
                        # SECURITY (FEAT-168): splice only the canonical form parse_between emits.
                        if not is_canonical_between(str_value):
                            continue
                        where_cond.append(f"({key} {str_value})")
                    elif value in ('null', 'NULL'):
                        where_cond.append(
                            f"{key} IS NULL"
                        )
                    elif value in ('!null', '!NULL'):
                        where_cond.append(
                            f"{key} IS NOT NULL"
                        )
                    elif end == '!':
                        # SECURITY: Escape the negated value
                        where_cond.append(
                            f"{name} != {Entity.quoteString(str_value)}"
                        )
                    elif str_value.startswith('!'):
                        _val = Entity.escapeString(str_value[1:])
                        where_cond.append(
                            f"{key} != {_val}"
                        )
                    else:
                        if isinstance(value, (int, bool)):
                            where_cond.append(
                                f"{key} = {value}"
                            )
                        else:
                            where_cond.append(
                                f"{key} = {Entity.quoteString(value)}"
                            )
                elif isinstance(value, (int, bool)):
                    where_cond.append(
                        f"{key} = {value}"
                    )
                else:
                    where_cond.append(
                        f"{key} = {Entity.escapeString(value)}"
                    )
            # build WHERE
            if where_cond:
                if _sql.count('and_cond') > 0:
                    _and = ' AND '.join(where_cond)
                    _filter = f' AND {_and}'
                    _sql = _sql.format_map(SafeDict(and_cond=_filter))
                elif _sql.count('where_cond') > 0:
                    _and = ' AND '.join(where_cond)
                    _filter = f' WHERE {_and}'
                    _sql = _sql.format_map(SafeDict(where_cond=_filter))
                elif _sql.count('filter') > 0:
                    _and = ' AND '.join(where_cond)
                    _filter = f' WHERE {_and}'
                    _sql = _sql.format_map(SafeDict(filter=_filter))
                else:
                    # need to attach the condition
                    _and = ' AND '.join(where_cond)
                    if 'WHERE' in _sql:
                        _filter = f' AND {_and}'
                    else:
                        _filter = f' WHERE {_and}'
                    _sql = f'{_sql}{_filter}'
        if '{where_cond}' in _sql:
            _sql = _sql.format_map(SafeDict(where_cond=''))
        if '{and_cond}' in _sql:
            _sql = _sql.format_map(SafeDict(and_cond=''))
        if '{filter}' in _sql:
            _sql = _sql.format_map(SafeDict(filter=''))
        return _sql
