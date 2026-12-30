# cython: language_level=3, embedsignature=True
# Copyright (C) 2018-present Jesus Lara
#
# file: abstract.pyx
"""
Basic SQL Parser.
"""
import asyncio
import re
from typing import Union
from functools import partial
from datamodel.typedefs import NullDefault, SafeDict
from ..exceptions import EmptySentence, ParserError
from ..types.validators import Entity, field_components, quote_sql_literal
from .filter_values import base_key, has_between_prefix, is_canonical_between, is_comparison_dict
from .partial_matching import (
    build_like_pattern, like_escape_bang, restore_braces, sql_like_literal,
    validate_partial_match_dict,
)
from .abstract cimport AbstractParser

# Try to import Rust extension for accelerated parsing
try:
    from querysource.qs_parsers import _qs_parsers as _rs
    HAS_RUST = True
except ImportError:
    HAS_RUST = False


COMPARISON_TOKENS = ('>=', '<=', '<>', '!=', '<', '>',)


cdef Py_ssize_t _find_kw_at_depth(str sql, str keyword, int target_depth):
    """Locate ``keyword`` at the given parenthesis depth.

    Skips content inside single-quoted string literals (with `''` escapes) and
    double-quoted ones (with backslash escapes).
    Mirrors `find_keyword_at_depth` in rust/src/sql_parser.rs and is used to
    pick the *outer* GROUP BY in queries that contain CTEs or subqueries
    with their own GROUP BY clause. Returns -1 if no match is found.
    """
    cdef Py_ssize_t i = 0
    cdef Py_ssize_t n = len(sql)
    cdef Py_ssize_t kw_len = len(keyword)
    cdef int depth = 0
    cdef str quote = ''
    cdef str keyword_upper = keyword.upper()
    cdef str c
    while i < n:
        c = sql[i]
        if quote:
            if quote == '"' and c == "\\":
                # Backslash escapes the next character inside a double-quoted literal.
                i += 2
                continue
            if c == quote:
                # SQL standard: '' inside a string literal is an escaped quote
                if quote == "'" and i + 1 < n and sql[i + 1] == "'":
                    i += 2
                    continue
                quote = ''
            i += 1
            continue
        if c == "'" or c == '"':
            quote = c
            i += 1
            continue
        if c == "(":
            depth += 1
            i += 1
            continue
        if c == ")":
            depth -= 1
            i += 1
            continue
        if depth == target_depth and i + kw_len <= n:
            if sql[i:i + kw_len].upper() == keyword_upper:
                if (i == 0 or not sql[i - 1].isalnum()) and \
                   (i + kw_len >= n or not sql[i + kw_len].isalnum()):
                    return i
        i += 1
    return -1


cdef Py_ssize_t _find_first_kw_at_depth(str sql, tuple keywords, int target_depth):
    """Earliest occurrence of any keyword in ``keywords`` at ``target_depth``."""
    cdef Py_ssize_t best = -1
    cdef Py_ssize_t pos
    for kw in keywords:
        pos = _find_kw_at_depth(sql, kw, target_depth)
        if pos != -1 and (best == -1 or pos < best):
            best = pos
    return best


cdef str sql_partial_match_condition(str col, object entry, str operand):
    """Render one partial-matching operator for generic SQL (FEAT-180, spec §2).

    Uses ``ESCAPE '!'`` for escaped operators and ``LOWER()`` folding for ``i*``.
    A backslash in an operand is doubled (MySQL-safe); on engines that read it
    literally it matches two backslashes.

    Raises:
        ParserError: for regex operators (PostgreSQL only).
    """
    cdef str like
    cdef str lit
    cdef str esc
    if entry.kind == 'regex':
        raise ParserError(f"{entry.name} on '{col}': regex operators are not supported by this query parser")
    like = 'NOT LIKE' if entry.negated else 'LIKE'
    lit = sql_like_literal(build_like_pattern(entry, operand, escaper=like_escape_bang))
    esc = " ESCAPE '!'" if entry.escape else ""
    if entry.insensitive:
        return f"LOWER({col}) {like} LOWER({lit}){esc}"
    return f"{col} {like} {lit}{esc}"


cdef class SQLParser(AbstractParser):
    """ SQL Parser. """
    def __init__(
        self,
        *args,
        **kwargs
    ):
        super(SQLParser, self).__init__(
            *args,
            **kwargs
        )
        # FEAT-180: only the SQL dialects understand the partial-matching dict operators.
        self.supports_partial_match = True
        self.valid_operators: tuple = ('<', '>', '>=', '<=', '<>', '!=', 'IS NOT', 'IS')
        self.tablename: str = '{schema}.{table}'
        self._base_sql: str = 'SELECT {fields} FROM {tablename} {filter} {grouping} {offset} {limit}'
        # Schema based:
        if self.schema_based is True:
            self.tablename = '{schema}.{table}'
        else:
            self.tablename = '{table}'
        # DOTALL to handle multiline SELECT clauses
        self._select_pattern = re.compile(
            r"(SELECT\s+)(.*?)(?=\bFROM\b)",
            re.IGNORECASE | re.DOTALL
        )

    async def get_sql(self):
        return await self.build_query()

    async def filter_conditions(self, sql):
        """
        Options for Filtering.
        """
        # Rust fast path: delegate entire WHERE-building to Rust
        if HAS_RUST and self.filter:
            try:
                return _rs.filter_conditions(sql, dict(self.filter), dict(self.cond_definition))
            except Exception as exc:
                # fall through to the Cython implementation (raises ParserError on invalid operands)
                self.logger.warning(
                    "Rust filter_conditions failed, falling back to Cython: %s", exc
                )
        # --- Cython fallback (FEAT-103 hardened) ---
        _sql = sql
        if self.filter:
            where_cond = []
            for key, value in self.filter.items():
                # SECURITY: Validate key as a safe SQL identifier.
                # Numeric keys are double-quoted; valid identifiers pass through;
                # any key with unsafe chars (quotes, spaces, SQL punctuation) is rejected.
                try:
                    if isinstance(int(key), (int, float)):
                        key = f'"{key}"'
                    else:
                        # Non-numeric key: validate all chars are identifier-safe
                        stripped = key.rstrip('|!~#@:')
                        if not all(c.isalnum() or c == '_' or c == '.' for c in stripped):
                            # Key contains unsafe chars — skip (reject) this condition
                            continue
                except (ValueError, TypeError):
                    # Non-numeric key: apply same identifier check
                    stripped = key.rstrip('|!~#@:')
                    if not all(c.isalnum() or c == '_' or c == '.' for c in stripped):
                        continue
                try:
                    _format = self.cond_definition[base_key(key)]
                except KeyError:
                    _format = None
                field_comp = field_components(key)
                if field_comp:
                    _, name, end = field_comp[0]
                else:
                    name, end = key, ''
                # if format is not defined, need to be determined
                if isinstance(value, dict):
                    if not value:
                        continue
                    entry = validate_partial_match_dict(
                        key, value, supports_regex=self.supports_regex_filter
                    )
                    if entry is not None:
                        where_cond.append(
                            sql_partial_match_condition(base_key(key), entry, next(iter(value.values())))
                        )
                        continue
                    if is_comparison_dict(value):
                        parts = [
                            f"{key} {op} {quote_sql_literal(v) if isinstance(v, str) else str(v)}"
                            for op, v in value.items()
                        ]
                        where_cond.append(parts[0] if len(parts) == 1 else '(' + ' AND '.join(parts) + ')')
                        continue
                    op, v = next(reversed(value.items()))  # never popitem(): the filter dict is the caller's
                    # SECURITY: Operator must be in allowlist
                    if op in COMPARISON_TOKENS:
                        # SECURITY: Escape the comparison value
                        safe_v = quote_sql_literal(v) if isinstance(v, str) else str(v)
                        where_cond.append(f"{key} {op} {safe_v}")
                    else:
                        # currently, discard any non-supported comparison token
                        continue
                elif isinstance(value, list):
                    fval = value[0]
                    # SECURITY: Operator must be in allowlist
                    if fval in self.valid_operators:
                        # SECURITY: Escape the second value
                        safe_v = quote_sql_literal(str(value[1])) if value[1] not in ('null', 'NULL') else str(value[1])
                        where_cond.append(f"{key} {fval} {safe_v}")
                    else:
                        # is a list of values → IN clause; each item escaped
                        val = ','.join(
                            [
                                "{}".format(quote_sql_literal(v)) for v in value
                            ]
                        )  # pylint: disable=C0209
                        # check for operator
                        if end == '!':
                            where_cond.append(f"{name} NOT IN ({val})")
                        else:
                            where_cond.append(f"{key} IN ({val})")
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
                            f"{name} != {quote_sql_literal(str_value)}"
                        )
                    elif str_value.startswith('!'):
                        where_cond.append(
                            f"{key} != {quote_sql_literal(str_value[1:])}"
                        )
                    else:
                        where_cond.append(
                            f"{key}={quote_sql_literal(value)}"
                        )
                elif isinstance(value, bool):
                    # Boolean literals are safe SQL values (True/False)
                    where_cond.append(
                        f"{key} = {value}"
                    )
                else:
                    where_cond.append(
                        f"{key}={quote_sql_literal(value)}"
                    )
            # build WHERE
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

    async def group_by(self, sql: str):
        # Rust fast path
        if HAS_RUST and self.grouping:
            return _rs.group_by(sql, list(self.grouping))
        # --- Cython fallback ---
        # TODO: adding GROUP BY GROUPING SETS OR ROLLUP
        cdef Py_ssize_t gb_pos
        cdef Py_ssize_t after_gb
        cdef Py_ssize_t end_pos
        cdef Py_ssize_t suffix_match
        if self.grouping:
            # Only consider the *outer* GROUP BY (depth 0). A GROUP BY nested
            # inside a CTE or subquery must not be modified — appending columns
            # to it would splice the inner GROUP BY into the outer FROM clause.
            gb_pos = _find_kw_at_depth(sql, "GROUP BY", 0)
            if gb_pos != -1:
                after_gb = gb_pos + 8  # len("GROUP BY")
                suffix_match = _find_first_kw_at_depth(
                    sql[after_gb:],
                    ("HAVING", "ORDER", "LIMIT", "WHERE"),
                    0,
                )
                end_pos = after_gb + suffix_match if suffix_match != -1 else len(sql)
                current_columns = [
                    col.strip() for col in sql[after_gb:end_pos].split(",")
                ]
                all_columns = current_columns + list(self.grouping)
                sql = (
                    sql[:gb_pos].rstrip()
                    + " GROUP BY "
                    + ", ".join(all_columns)
                    + " "
                    + sql[end_pos:].lstrip()
                ).strip()
            else:
                if isinstance(self.grouping, str):
                    group = self.grouping
                else:
                    group = ', '.join(self.grouping)
                # No outer GROUP BY yet: it must precede an outer ORDER BY /
                # LIMIT / OFFSET (e.g. hard-coded in a slug's query_raw).
                end_pos = _find_first_kw_at_depth(sql, ("ORDER BY", "LIMIT", "OFFSET"), 0)
                if end_pos > 0 and sql[end_pos - 1] == '{':
                    end_pos -= 1  # a `{limit}` / `{offset}` placeholder: stop before its brace
                if end_pos != -1:
                    sql = f"{sql[:end_pos].rstrip()} GROUP BY {group} {sql[end_pos:].lstrip()}"
                else:
                    sql = f"{sql} GROUP BY {group}"
        return sql

    async def order_by(self, sql: str):
        # Rust fast path
        if HAS_RUST and self.ordering:
            if isinstance(self.ordering, list):
                return _rs.order_by(sql, self.ordering)
            else:
                return _rs.order_by(sql, [self.ordering])
        # --- Cython fallback ---
        cdef Py_ssize_t ob_pos
        cdef Py_ssize_t after_ob
        cdef Py_ssize_t end_pos
        if isinstance(self.ordering, list):
            if not self.ordering:
                return sql
            order = ', '.join(self.ordering)
        else:
            order = self.ordering
        # An outer ORDER BY already in the query (e.g. hard-coded in a slug's
        # query_raw) is extended with the requested columns as tie-breakers;
        # appending a second ORDER BY is a syntax error. ORDER BY nested in a
        # subquery, CTE or window (OVER (...)) sits at depth > 0 and is ignored.
        ob_pos = _find_kw_at_depth(sql, "ORDER BY", 0)
        if ob_pos == -1:
            return f"{sql} ORDER BY {order}"
        after_ob = ob_pos + 8  # len("ORDER BY")
        end_pos = _find_first_kw_at_depth(sql[after_ob:], ("LIMIT", "OFFSET", "FETCH", "FOR"), 0)
        end_pos = after_ob + end_pos if end_pos != -1 else len(sql)
        if 0 < end_pos < len(sql) and sql[end_pos - 1] == '{':
            end_pos -= 1  # a `{limit}` / `{offset}` placeholder: stop before its brace
        head = sql[:end_pos].rstrip()
        tail = sql[end_pos:].lstrip()
        return f"{head}, {order} {tail}" if tail else f"{head}, {order}"

    async def limiting(self, sql: str, limit: Union[str, int] = None, offset: Union[str, int] = None):
        # Rust fast path
        if HAS_RUST:
            return _rs.limiting(sql, str(limit) if limit else '', str(offset) if offset else '')
        # --- Cython fallback ---
        if '{limit}' in sql:
            if limit:
                limit = f"LIMIT {limit}"
            sql = sql.format_map(SafeDict(limit=limit))
        elif limit:
            sql = f"{sql} LIMIT {limit}"
        if '{offset}' in sql:
            if offset:
                offset = f"OFFSET {offset}"
                sql = sql.format_map(SafeDict(offset=offset))
        elif offset:
            sql = f"{sql} OFFSET {offset}"

        return sql

    async def process_fields(self, sql: str):
        # Rust fast path
        if HAS_RUST and isinstance(self.fields, list) and len(self.fields) > 0:
            return _rs.process_fields(sql, self.fields, bool(self._add_fields), self.query_raw)
        # --- Cython fallback ---
        if isinstance(self.fields, list) and len(self.fields) > 0:
            if self._add_fields:
                # Only add new fields if requested:
                match = self._select_pattern.search(sql)
                if match:
                    # Extract the current SELECT fields
                    _fields = [field.strip() for field in match.group(2).split(",")]
                    # Add the new fields after the current fields
                    all_fields = _fields + self.fields
                    # Reconstruct the SQL query with the modified SELECT clause
                    sql = sql[:match.start(2)] + ' ' + ", ".join(all_fields) + ' ' + sql[match.end(2):]
                    return sql
            sql = sql.replace(' * FROM', ' {fields} FROM')
            fields = ', '.join(self.fields)
            sql = sql.format_map(SafeDict(fields=fields))
        elif isinstance(self.fields, str):
            sql = sql.replace(' * FROM', ' {fields} FROM')
            fields = ', '.join(self.fields.split(','))
            sql = sql.format_map(SafeDict(fields=fields))
        elif '{fields}' in self.query_raw:
            self._conditions.update({'fields': '*'})
        return sql

    async def build_query(self, querylimit: int = None, offset: int = None):
        """
        build_query.
        Last Step: Build a SQL Query.
        """
        sql = self.query_raw
        # check table and schema names:
        if '{schema}' in sql:
            sql = sql.format_map(SafeDict(schema=self.schema, table=self.tablename))
        elif '{table}' in sql:
            sql = sql.format_map(SafeDict(table=self.tablename))
        sql = await self.process_fields(sql)
        # add query options
        ## TODO: Function FILTERS (called in threads)
        for _, func in self.get_query_filters().items():
            fn, args = func
            func = partial(fn, args, where=self.filter, program=self.program_slug)
            result, ordering = await asyncio.get_event_loop().run_in_executor(
                self._executor, func
            )
            self.filter = {**self.filter, **result}
            if ordering:
                self.ordering = self.ordering + ordering
        # add filtering conditions
        sql = self.filtering_options(sql)
        # processing filter options
        sql = await self.filter_conditions(sql)
        # processing conditions
        sql = await self.group_by(sql)
        if self.ordering:
            sql = await self.order_by(sql)
        if querylimit:
            sql = await self.limiting(sql, querylimit, offset)
        elif self.querylimit:
            sql = await self.limiting(sql, self.querylimit, self._offset)
        else:
            sql = await self.limiting(sql, '')
        if isinstance(self._conditions, dict):
            try:
                sql = sql.format_map(SafeDict(**self._conditions))
                sql = sql.format_map(NullDefault())
            except ValueError:
                pass
        # default null setters
        # FEAT-172: every format_map pass is done; turn brace sentinels back into braces.
        sql = restore_braces(sql)
        self.query_parsed = sql
        if self.query_parsed == '' or self.query_parsed is None:
            raise EmptySentence(
                'QS SQL Error, no SQL query to parse.'
            )
        return self.query_parsed
