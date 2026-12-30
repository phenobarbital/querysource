# cython: language_level=3, embedsignature=True, boundscheck=False, wraparound=False
# Copyright (C) 2018-present Jesus Lara
#
# file: abstract.pyx
"""
AbstractParser.

Base class for all QuerySource parsers.
"""
from abc import abstractmethod
import asyncio
from navconfig.logging import logging
from asyncdb import AsyncDB
from . import QS_FILTERS, QS_VARIABLES
from ..types import to_flag
from ..models import QueryObject, QueryModel
from ..exceptions import EmptySentence, ParserError
from ..conf import REDIS_URL
from ..types.validators import Entity, is_valid, field_components
from .partial_matching import validate_partial_match_dict
from .filter_values import (
    TYPED_FILTER_FORMATS,
    base_key,
    is_comparison_dict,
    parse_between,
    template_fields,
)
from ..utils.parseqs import is_parseable


cdef tuple START_TOKENS = ('@', '$', '~', '^', '?', '*')
cdef tuple END_TOKENS = ('|', '&', '!', '<', '>')
cdef tuple KEYWORD_TOKENS = ('::', '@>', '<@', '->', '->>', '>=', '<=', '<>', '!=', '<', '>')


cdef class AbstractParser:
    """Base class for all QuerySource parsers."""

    def __cinit__(
        self,
        *args,
        definition: object,
        conditions: object,
        query: str = None,
        **kwargs
    ):
        self._name_ = type(self).__name__
        self.logger = logging.getLogger(f'QS.Parser.{self._name_}')
        self.query_raw = query
        self.query_parsed = None
        self.schema_based = kwargs.pop('schema_based', False)
        self._limit = kwargs.pop('max_limit', 0)
        self.string_literal = kwargs.pop('string_literal', False)
        self.definition = definition if definition else None
        # FEAT-184: caller identity resolved once by QS/BaseProvider.
        self.principal = kwargs.pop('principal', None)
        self.userinfo = kwargs.pop('userinfo', None)
        self.user_filter_applied = ()
        self._distinct = False
        self.set_attributes()
        self.define_conditions(conditions)
        # Lazy Redis — initialized on first use via _get_redis()
        self._redis = None

    def __init__(self, *args, **kwargs):
        """Constructor."""
        pass

    def __str__(self):
        return f"<{type(self).__name__}>"

    def __repr__(self):
        return f"<{type(self).__name__}>"

    cdef object _get_redis(self):
        """Lazy Redis connection initialization."""
        if self._redis is None:
            self._redis = AsyncDB('redis', dsn=REDIS_URL)
        return self._redis

    cdef void set_attributes(self):
        self._query_filters = {}
        self._hierarchy = []
        self.fields = []
        self.params = {}
        self._limit = 0
        self._offset = 0
        self._conditions = {}
        self.attributes = {}
        self.filter = {}
        self.filter_options = {}
        self.ordering = []
        self.grouping = []
        self.having = {}
        self.program_slug = None
        self.tablename = None
        self.schema = None
        self.database = None
        self.refresh = False
        self.querylimit = 0
        self.cond_definition = {}
        self._slug = None
        self._paged = False
        self._page_ = 0
        self._add_fields = False
        self._safe_substitution = False
        self.c_length = 0
        self.supports_regex_filter = False
        self.supports_partial_match = False
        self._typed_filter_keys = set()
        self._saved_filter_keys = frozenset()

    cdef void define_conditions(self, object conditions):
        """Build the options needed by every query in QuerySource."""
        if isinstance(conditions, dict):
            qobj = QueryObject(**conditions)
        else:
            qobj = conditions
        self.conditions = qobj
        if self.definition:
            self.attributes = self.definition.attributes
        if not self.attributes:
            self.attributes = {}
        self._safe_substitution = self.attributes.get('safe_substitution', False)
        if not self.query_raw:
            if self.definition:
                self.query_raw = self.definition.query_raw
            else:
                try:
                    self.query_raw = qobj.query_raw
                except KeyError:
                    pass
        if not self.query_raw:
            raise EmptySentence(
                "Parse: Cannot Work with an Empty Sentence."
            )

    cpdef str query(self):
        return self.query_parsed

    cpdef bint is_paged(self):
        """Return whether pagination was requested (parsed ``paged`` condition).

        Returns:
            bool: the coerced ``paged`` flag (see FEAT-149 ``to_flag`` truth table).
        """
        return self._paged

    async def get_query(self):
        return await self.build_query()

    cpdef object sentence(self, str sentence):
        self.query_raw = sentence
        return self

    @abstractmethod
    async def build_query(self):
        """Build a QuerySource Query."""

    # ------------------------------------------------------------------
    # Synchronous option extractors (replace asyncio.gather overhead)
    # ------------------------------------------------------------------

    cdef void _extract_options(self):
        """Extract all query options synchronously — no event loop overhead."""
        self._parse_hierarchy_sync()
        self._program_slug_sync()
        self._query_slug_sync()
        self._query_refresh_sync()
        self._query_fields_sync()
        self._query_limit_sync()
        self._offset_pagination_sync()
        self._grouping_sync()
        self._having_sync()
        self._ordering_sync()
        self._filter_options_sync()
        self._qry_options_sync()
        self._query_filter_sync()
        self._qs_filters_sync()
        self._user_filter_sync()
        self._col_definition_sync()

    cdef void _parse_hierarchy_sync(self):
        try:
            self._hierarchy = self.conditions.pop('hierarchy', [])
        except (KeyError, AttributeError):
            self._hierarchy = []

    cdef void _program_slug_sync(self):
        try:
            self.program_slug = self.definition.program_slug
        except (KeyError, IndexError, AttributeError):
            self.program_slug = None

    cdef void _query_slug_sync(self):
        try:
            self._slug = self.definition.query_slug
        except (KeyError, IndexError, AttributeError):
            try:
                self._slug = self.conditions.pop('slug', None)
            except (KeyError, AttributeError):
                self._slug = None

    cdef void _query_refresh_sync(self):
        cdef object refresh = None
        try:
            refresh = self.conditions.pop('refresh', False)
            self.refresh = to_flag(refresh)
        except (KeyError, AttributeError):
            self.refresh = False
        except ValueError:
            self.logger.warning(
                "Unrecognized 'refresh' condition value %s; treating as False",
                repr(refresh)[:64]
            )
            self.refresh = False

    cdef void _query_fields_sync(self):
        self.fields = self.conditions.pop('fields', [])
        if not self.fields:
            try:
                self.fields = self.definition.fields
            except AttributeError:
                self.fields = []

    cdef void _query_limit_sync(self):
        try:
            self.querylimit = int(self.conditions.pop('_limit', 0))
            if not self.querylimit:
                self.querylimit = int(self.conditions.pop('querylimit', 0))
        except (KeyError, AttributeError):
            self.querylimit = 0

    cdef void _offset_pagination_sync(self):
        cdef object paged
        try:
            self._offset = self.conditions.pop('_offset', 0)
        except (KeyError, AttributeError):
            self._offset = 0
        try:
            paged = self.conditions.pop('paged', False)
            self._paged = to_flag(paged)
        except (KeyError, AttributeError):
            self._paged = False
        except ValueError:
            self.logger.warning(
                "Unrecognized 'paged' condition value %s; treating as False",
                repr(paged)[:64]
            )
            self._paged = False
        try:
            self._page_ = self.conditions.pop('page', 0)
        except (KeyError, AttributeError):
            self._page_ = 0

    cdef void _grouping_sync(self):
        cdef object group1 = []
        cdef object group2 = []
        try:
            group1 = self.conditions.pop('group_by', [])
        except AttributeError:
            pass
        try:
            group2 = self.conditions.pop('grouping', [])
        except AttributeError:
            pass
        if isinstance(group1, str):
            group1 = [a.strip() for a in group1.split(',')]
        if isinstance(group2, str):
            group2 = [a.strip() for a in group2.split(',')]
        self.grouping = (group1 or []) + (group2 or [])
        if not self.grouping:
            try:
                self.grouping = self.definition.grouping
            except AttributeError:
                self.grouping = []

    cdef void _having_sync(self):
        """Pop the ``having`` condition so it never becomes a WHERE filter (FEAT-153).

        The value is kept as-is (validated later by the JSONB-unnest planner, which
        raises ``ParserError`` for non-mapping values); ``None`` becomes ``{}``.
        """
        try:
            self.having = self.conditions.pop('having', {})
        except (KeyError, AttributeError):
            self.having = {}
        if self.having is None:
            self.having = {}

    cdef void _ordering_sync(self):
        cdef object order1 = []
        cdef object order2 = []
        try:
            order1 = self.conditions.pop('order_by', [])
        except AttributeError:
            pass
        try:
            order2 = self.conditions.pop('ordering', [])
        except AttributeError:
            pass
        if isinstance(order1, str):
            order1 = [a.strip() for a in order1.split(',')]
        if isinstance(order2, str):
            order2 = [a.strip() for a in order2.split(',')]
        self.ordering = (order1 or []) + (order2 or [])
        if not self.ordering:
            try:
                self.ordering = self.definition.ordering
            except AttributeError:
                pass

    cdef void _filter_options_sync(self):
        try:
            self.filter_options = self.conditions.pop('filter_options', {})
        except (KeyError, AttributeError):
            self.filter_options = {}

    cdef void _qry_options_sync(self):
        try:
            self._qry_options = self.conditions.pop('qry_options', {})
        except (KeyError, AttributeError):
            self._qry_options = {}

    cdef void _refuse_saved(self, object keys) except *:
        """Reject caller filters that target a slug's saved-filter column."""
        cdef object key
        cdef object column
        if not self._saved_filter_keys or not isinstance(keys, dict):
            return
        for key in keys:
            if not isinstance(key, str):
                continue
            # SECURITY (FEAT-191): _process_element also strips a key prefix (``!org``, ``@org``).
            comps = field_components(key)
            for column in (base_key(key), base_key(comps[0][1]) if comps else key):
                if column in self._saved_filter_keys:
                    raise ParserError(
                        f"filter on '{column}' conflicts with the saved filter of this query"
                    )

    cdef void _refuse_unfaithful(self, object entries) except *:
        """Reject caller filters a template placeholder cannot express (FEAT-191)."""
        cdef object key
        cdef object val
        cdef str column
        if not isinstance(entries, dict):
            return
        fields = template_fields(self.query_raw or '')
        for key, val in entries.items():
            if not isinstance(key, str):
                continue
            column = base_key(key)
            if column in fields and (
                key != column
                or isinstance(val, dict)
                or (
                    isinstance(val, list)
                    and val
                    and val[0] in ('<', '>', '>=', '<=', '<>', '!=', 'IS', 'IS NOT')
                )
            ):
                raise ParserError(
                    f"filter on '{column}' cannot be applied to a template placeholder"
                )

    cdef void _query_filter_sync(self) except *:
        """AND the caller's filter with ``definition.filtering`` (FEAT-191).

        Raises ParserError when both use the same base column, or when the saved
        filter is set but is not a dict.
        """
        cdef object caller = {}
        cdef object saved = {}
        try:
            caller = self.conditions.pop('where_cond', {})
        except (KeyError, AttributeError):
            pass
        if not caller:
            try:
                caller = self.conditions.pop('filter', {})
            except (KeyError, AttributeError):
                pass
        if not isinstance(caller, dict):
            caller = {}
        try:
            saved = self.definition.filtering
        except (TypeError, AttributeError):
            saved = {}
        if not saved:
            saved = {}
        elif not isinstance(saved, dict):
            # SECURITY (FEAT-191): never run a query without its saved restriction.
            raise ParserError("the saved filter of this query is not a mapping")
        self._saved_filter_keys = (
            frozenset(base_key(key) for key in saved)
            if saved else frozenset()
        )
        self._refuse_saved(caller)
        self.filter = {**saved, **caller}

    cdef void _qs_filters_sync(self):
        cdef str _filter_name
        for _filter_name, fn in QS_FILTERS.items():
            if _filter_name in self.conditions:
                _f = self.conditions.pop(_filter_name)
                self._query_filters[_filter_name] = (fn, _f)

    cpdef void _user_filter_sync(self) except *:
        """Merge the caller's compiled per-user predicates into ``self.filter`` (FEAT-184).

        No-op unless ``definition.user_filtering`` is truthy. Raises
        ``UserFilterDenied`` (403) or ``ConfigError`` (500) unchanged.
        """
        cdef object result
        cdef dict merged
        if self.definition is None or not getattr(self.definition, 'user_filtering', False):
            self.user_filter_applied = ()
            return
        # Lazy import: querysource.auth pulls queries.describe/models (import cycle guard).
        from ..auth.user_filter import compile_user_filter
        result = compile_user_filter(
            getattr(self.definition, 'user_filter_options', None),
            program_slug=self.program_slug,
            principal=self.principal,
            userinfo=self.userinfo,
            slug=self._slug,
            logger=self.logger,
        )
        if result.predicates:
            self.logger.debug(
                "user_filter overwriting caller filter keys: %s",
                set(self.filter or {}) & set(result.predicates),
            )
        # New dict on purpose: self.filter may alias the cached definition.filtering (spec §7).
        merged = {**(self.filter or {}), **result.predicates}
        self.filter = merged
        self.user_filter_applied = tuple(result.applied)

    cdef void _col_definition_sync(self):
        self.cond_definition = self.conditions.pop('cond_definition', {})
        if self.definition and self.definition.cond_definition:
            self.cond_definition = {
                **self.cond_definition,
                **self.definition.cond_definition
            }
        try:
            if self.conditions.coldef:
                self.cond_definition = {
                    **self.cond_definition,
                    **self.conditions.coldef
                }
                del self.conditions.coldef
        except (KeyError, AttributeError):
            pass
        if self.cond_definition:
            self.c_length = len(self.cond_definition)
        else:
            self.c_length = 0
            self.cond_definition = {}

    # ------------------------------------------------------------------
    # Legacy async wrappers (kept for subclass compatibility)
    # ------------------------------------------------------------------

    async def _parse_hierarchy(self):
        self._parse_hierarchy_sync()

    async def _program_slug(self):
        self._program_slug_sync()

    async def _query_slug(self):
        self._query_slug_sync()

    async def _query_refresh(self):
        self._query_refresh_sync()

    async def _query_fields(self):
        self._query_fields_sync()

    async def _query_limit(self):
        self._query_limit_sync()

    async def _offset_pagination(self):
        self._offset_pagination_sync()

    async def _grouping(self):
        self._grouping_sync()

    async def _ordering(self):
        self._ordering_sync()

    async def _filter_options(self):
        self._filter_options_sync()

    async def _query_filter(self):
        self._query_filter_sync()

    async def _qs_filters(self):
        self._qs_filters_sync()

    async def _col_definition(self):
        self._col_definition_sync()

    cpdef dict get_query_filters(self):
        return self._query_filters

    # ------------------------------------------------------------------
    # set_options — now synchronous extraction + async Redis path
    # ------------------------------------------------------------------

    async def set_options(self):
        """Set the options for the query."""
        if not self.tablename:
            self.tablename = self.conditions.pop('tablename', None)
        if not self.schema:
            self.schema = self.conditions.pop('schema', None)
        if not self.database:
            self.database = self.conditions.pop('database', None)
        self._distinct = bool(self.conditions.pop('distinct', False))
        self._add_fields = self.conditions.pop('add_fields', False)
        # Synchronous extraction — no asyncio.gather overhead
        self._extract_options()
        # other options are set of conditions
        try:
            params = {}
            conditions = dict(self.conditions) if self.conditions else {}
            try:
                def_conditions = self.definition.conditions
                if def_conditions is None:
                    def_conditions = {}
            except AttributeError:
                def_conditions = {}
            params = conditions.pop('conditions', {})
            if params is None:
                params = {}
            self._refuse_saved(conditions)
            self._refuse_saved(params)
            self._refuse_unfaithful(conditions)
            self._refuse_unfaithful(params)
            conditions = {**def_conditions, **conditions, **params}
            await self._parser_conditions(
                conditions=conditions
            )
        except KeyError as err:
            self.logger.warning(f'set_options KeyError: {err}')
        return self

    cdef object _get_function_replacement(self, object function, str key, object val):
        fn = QS_VARIABLES.get(function, None)
        if fn is None:
            raise ParserError(f"unknown variable '@{function}'")
        if callable(fn):
            return fn(key, val)
        return None

    async def _get_operational_value(self, value: object, connection: object) -> object:
        try:
            return None
        except Exception:
            return None

    cpdef str filtering_options(self, str sentence):
        """Add Filter Options."""
        self._refuse_saved(self.filter_options)
        self._refuse_unfaithful(self.filter_options)
        if self.filter_options:
            self.filter = {**(self.filter or {}), **self.filter_options}
            if 'where_cond' not in sentence or 'filter' not in sentence:
                return f'{sentence!s} {{filter}}'
        return sentence

    async def _parser_conditions(self, conditions: dict):
        redis = self._get_redis()
        async with await redis.connection() as conn:
            _filter = await self.set_conditions(conditions, conn)
            await self.set_where(_filter, conn)
        return self

    cdef object _merge_conditions_and_filters(self, dict conditions):
        """Merge conditions with filters, handling potential TypeError."""
        try:
            return {**conditions, **self.filter}
        except TypeError:
            return conditions

    cdef bint _handle_keys(self, str key, object val, dict _filter):
        cdef object _type = self.cond_definition.get(key, None)
        cdef str prefix
        cdef str fn
        cdef object result
        if isinstance(val, dict):
            if not val:
                return False
            op, value = next(reversed(val.items()))  # never popitem(): the dict is the caller's
            result = is_valid(key, value, _type)
            self._conditions[key] = {op: result}
            return True
        comps = field_components(str(val))
        if comps:
            prefix, fn, _ = comps[0]
            if prefix == '@':
                result = self._get_function_replacement(fn, key, val)
                result = is_valid(key, result, _type)
                self._conditions[key] = result
                return True
        else:
            return False
        return False

    async def _process_element(self, name: str, value: object, connection: object):
        """Process a single element and return the key-value pair to be added to the filter."""
        comps = field_components(name)
        if not comps:
            return name, value
        _, key, _ = comps[0]
        if key in self.cond_definition:
            if self._handle_keys(key, value, {}):
                return None
            _type = self.cond_definition.get(key, None)
            if new_val := await self._get_operational_value(value, connection):
                result = new_val
            else:
                try:
                    result = is_valid(key, value, _type)
                except (TypeError, ValueError) as exc:
                    self.logger.warning(
                        f'Error on: {key} = {value} with type {_type}, {exc}'
                    )
                    if isinstance(value, list):
                        return name, value
                    return None
            return key, result
        else:
            # Handle @-prefixed function replacements even for unknown keys
            if isinstance(value, str):
                val_comps = field_components(value)
                if val_comps:
                    prefix, fn, _ = val_comps[0]
                    if prefix == '@':
                        result = self._get_function_replacement(fn, key, value)
                        self._conditions[key] = result
                        return None
            return name, value

    async def set_conditions(self, conditions: dict, connection: object) -> dict:
        """Check if all conditions are valid and return the value."""
        elements = self._merge_conditions_and_filters(conditions)
        tasks = []
        _filter = {}

        explicit = self.filter if isinstance(self.filter, dict) else {}
        template = self.query_raw or ''
        fields = template_fields(template)
        self._refuse_unfaithful(explicit)
        for name, val in elements.items():
            base = base_key(name)
            if (
                name in explicit
                and base in self.cond_definition
                and base not in fields
            ):
                # FEAT-165: a typed column filtered explicitly stays a WHERE filter.
                _filter[name] = val
                self._typed_filter_keys.add(base)
                continue
            tasks.append(self._process_element(name, val, connection))
        results = await asyncio.gather(*tasks)

        for result in results:
            if result:
                key, value = result
                if key in self.cond_definition:
                    self._conditions[key] = value
                else:
                    _filter[key] = value
        return _filter

    cpdef object where_cond(self, dict where):
        self.filter = where
        return self

    async def _where_element(self, key, value, connection):
        """Process a single element for the WHERE clause."""

        base = base_key(key) if isinstance(key, str) else key
        cond_type = self.cond_definition.get(base)
        if base in self._typed_filter_keys and (
            cond_type in TYPED_FILTER_FORMATS
            or (cond_type in ('date', 'datetime') and isinstance(value, list) and len(value) == 2)
        ):
            if isinstance(value, str):
                # A BETWEEN string must never reach a builder unvalidated.
                clause = parse_between(key, value)
                if clause is not None:
                    return base_key(key), clause.render()
            return key, value

        if isinstance(value, dict):
            if not value:
                return key, value
            # FEAT-180: partial-matching operators are validated before any builder runs and
            # passed through raw — the dialect builder quotes them exactly once.
            if self.supports_partial_match and validate_partial_match_dict(
                key, value, supports_regex=self.supports_regex_filter
            ) is not None:
                return key, dict(value)
            # Never mutate the caller's dict (a linked dashboard may re-send it).
            if is_comparison_dict(value):
                return key, {
                    op: is_valid(key, v, noquote=self.string_literal)
                    for op, v in value.items()
                }
            # JSONB payloads / operators, qsurl ILIKE and mixed dicts reach the
            # builders unmodified: they own validation and quoting (FEAT-165).
            return key, dict(value)

        if isinstance(value, str):
            clause = parse_between(key, value)
            if clause is not None:
                return base_key(key), clause.render()
            parser = is_parseable(value)
            if parser:
                try:
                    value = parser(value)
                except (TypeError, ValueError):
                    pass

        # FEAT-167: a leading '!' negates the *rest* of the text, whatever it
        # contains (apostrophes, spaces...). field_components() only recognises
        # \w+ operands, so "!O'Brien" used to be pre-quoted as one literal and
        # lost its negation. Hand it raw to the builder, which strips the '!'
        # and quotes the operand exactly once.
        if isinstance(value, str) and len(value) > 1 and value[0] == '!':
            return key, value

        comps = field_components(str(value))
        if comps:
            prefix, fn, _ = comps[0]
            if prefix == '@':
                result = self._get_function_replacement(fn, key, value)
                result = is_valid(key, result, noquote=self.string_literal)
                return key, result
            elif prefix in ('|', '!', '&', '>', '<'):
                return key, value

        new_val = await self._get_operational_value(value, connection)
        if new_val:
            result = new_val
        else:
            result = is_valid(key, value, noquote=self.string_literal)

        return key, result

    async def set_where(self, _filter: dict, connection: object) -> object:
        """Set the WHERE clause conditions in parallel."""
        tasks = [self._where_element(key, value, connection) for key, value in _filter.items()]
        results = await asyncio.gather(*tasks)

        where_cond = {}
        for key, value in results:
            if key in where_cond:
                raise ParserError(f"conflicting filters for '{key}'")
            where_cond[key] = value
        self.filter = where_cond
        return self
