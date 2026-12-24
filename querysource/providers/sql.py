"""
Basic SQL Provider (using asyncdb).

Default QS database.
"""
import hashlib
from collections import defaultdict
from collections.abc import Callable
from typing import Any, Union

from aiohttp import web
from asyncdb.exceptions import DriverError, NoDataFound, ProviderError
from datamodel.typedefs import SafeDict

from ..exceptions import DataNotFound, ParserError, QueryException, UserFilterDenied
from ..interfaces.protected_tables import ensure_sql_writable
from ..models import QueryModel
from ..parsers.sql import SQLParser
from ..qs_parsers import HAS_RUST
from ..qsurl import capabilities as qsurl_caps

if HAS_RUST:
    from ..qs_parsers import _qs_parsers as _rs
from ..types.validators import is_empty
from .abstract import RAW_DEFINITION_REASON, RAW_QUERY_REASON, BaseProvider


class sqlProvider(BaseProvider):
    """
    sqlProvider.

    Basic SQL Provider for all RBD databases.
    """
    replacement: dict = {
        "fields": "*",
        "filterdate": "current_date",
        "firstdate": "current_date",
        "lastdate": "current_date",
        "where_cond": "",
        "and_cond": "",
        "filter": ""
    }

    __parser__ = SQLParser
    __user_filter_capable__ = True
    capabilities = qsurl_caps.BASE | {qsurl_caps.ALIAS, qsurl_caps.SORT, qsurl_caps.LIMIT, qsurl_caps.OFFSET}
    _PARSER_PLACEHOLDERS = (
        "{where_cond}",
        "{and_cond}",
        "{filter}",
        "{fields}",
        "{group_by}",
        "{grouping}",
        "{order_by}",
        "{ordering}",
        "{querylimit}",
        "{_limit}",
        "{_offset}",
        "{schema}",
        "{table}",
    )
    _PARSER_CONDITION_KEYS = frozenset({
        "where_cond", "and_cond", "filter", "conditions",
        "fields", "add_fields", "distinct",
        "group_by", "grouping", "having", "order_by", "ordering",
        "querylimit", "_limit", "_offset", "paged", "page",
        "filter_options", "qry_options",
        "tablename", "schema", "database",
    })

    @staticmethod
    def _query_preview(query: object, max_chars: int = 220) -> str:
        if not isinstance(query, str):
            return str(query)
        compact = " ".join(query.split())
        digest = hashlib.sha1(compact.encode("utf-8")).hexdigest()[:10]
        if len(compact) > max_chars:
            compact = f"{compact[:max_chars]}..."
        return f"len={len(query)} sha1={digest} sql={compact}"

    @classmethod
    def _needs_parser(cls, query: object) -> bool:
        if not isinstance(query, str):
            return False
        return any(token in query for token in cls._PARSER_PLACEHOLDERS)

    @classmethod
    def _has_parser_conditions(cls, conditions: object) -> bool:
        if not isinstance(conditions, dict):
            return False
        return any(key in cls._PARSER_CONDITION_KEYS for key in conditions.keys())

    def __init__(
        self,
        slug: str = '',
        query: Any = None,
        qstype: str = '',
        definition: Union[QueryModel, dict] = None,  # Model Object or a dictionary defining a Query.
        conditions: dict = None,
        request: web.Request = None,
        **kwargs
    ):
        self.is_raw = False
        super().__init__(
            slug=slug,
            query=query,
            qstype=qstype,
            definition=definition,
            conditions=conditions,
            request=request,
            **kwargs
        )
        if qstype == 'slug':
            if self._definition.is_raw is True:
                self.is_raw = True
                self._query = self._definition.query_raw
                self._check_raw_placeholders(self._query, RAW_DEFINITION_REASON)
        elif qstype == 'raw':
            self.is_raw = True  # calling without passing the parser:
            self._query = self.raw_query(self._query)
            self._check_raw_placeholders(self._query, RAW_QUERY_REASON)
        elif qstype == 'query':
            self._query = query
            self._logger.debug("= Query is:: %s", self._query_preview(self._query))
            # If query is already rendered and there are no parser placeholders,
            # skip parser path to avoid empty-condition parsing edge cases.
            if not self._conditions and not self._needs_parser(self._query):
                self.is_raw = True
        else:
            self._query = kwargs['query_raw']
            if kwargs['raw_query']:
                try:
                    self._query = self.raw_query(self._query)
                    self._logger.debug("= Query is:: %s", self._query_preview(self._query))
                except Exception as err:
                    raise DriverError(
                        f'DB Error: {err}'
                    ) from err

    async def prepare_connection(self) -> Callable:
        """Signal run before connection is made.
        """
        if not self._connection:
            raise QueryException(
                "Connection Object Missing for this Provider."
            )
        # For direct query mode, only use parser when it is truly required.
        if self._type == 'query':
            use_parser = self._needs_parser(self._query) or self._has_parser_conditions(self._conditions)
            if not use_parser:
                # FEAT-184: never run a user_filtering slug unparsed.
                self._refuse_unparsed_user_filtering()
                # Keep SQL untouched to avoid formatting collisions with
                # literals that contain braces (e.g. Postgres array/json syntax).
                return self
        if self.is_raw is True:
            self._refuse_unparsed_user_filtering()
            return self
        await super().prepare_connection()
        ## Parse Query:
        try:
            self._query = await self._parser.build_query()
        except Exception as ex:
            raise ParserError(
                f"Unable to parse Query: {ex}"
            ) from ex

    def _refuse_unparsed_user_filtering(self) -> None:
        """Raise ``UserFilterDenied(parser_required)`` when parsing is skipped."""
        if self.user_filtering_required():
            from ..auth.user_filter import REASON_PARSER_REQUIRED

            self._logger.warning(
                "user_filter denied slug=%s reason=%s provider=%s",
                self._slug,
                REASON_PARSER_REQUIRED,
                self.__name__,
            )
            raise UserFilterDenied(reason_code=REASON_PARSER_REQUIRED, slug=self._slug)

    def raw_query(self, query: str):
        # SECURITY (FEAT-103): Two-phase substitution:
        # Phase 1 — substitute trusted SQL fragments from `replacement` using
        #   safe_format_map (no-escape); these are internally assembled values.
        # Phase 2 — substitute untrusted request conditions using the validating
        #   substitution; rejects injection-shaped values.
        if HAS_RUST:
            # Phase 1: trusted replacement fragments
            sql = _rs.safe_format_map(query, self.replacement)
            # Phase 2: untrusted user-supplied conditions (if any)
            if self._conditions:
                try:
                    sql = _rs.safe_format_map_validated(
                        sql, self._udf_resolved_conditions(), self._get_cond_definition()
                    )
                except ValueError as err:
                    self._logger.warning(
                        "raw_query: validating substitution rejected conditions: %s", err
                    )
                    raise ParserError("Invalid query conditions") from err
            return sql
        # Fallback when Rust is unavailable (should not happen in production)
        # DIVERGENCE (FEAT-103): pure-Python fallback has no injection
        # validation and ignores cond_definition entirely — type hints
        # (e.g. "array") only take effect via the Rust path. Accepted
        # because the Rust extension is required in all supported
        # deployments; replicating context-aware validation in pure Python
        # would duplicate the security-critical logic in two places.
        conditions = {**self.replacement, **(self._conditions or {})}
        return query.format_map(
            defaultdict(str, SafeDict(**conditions))
        )

    def get_raw_query(self, query: str):
        # SECURITY (FEAT-103): same two-phase approach as raw_query.
        if HAS_RUST:
            sql = _rs.safe_format_map(query, self.replacement)
            if self._conditions:
                try:
                    sql = _rs.safe_format_map_validated(
                        sql, self._udf_resolved_conditions(), self._get_cond_definition()
                    )
                except ValueError as err:
                    self._logger.warning(
                        "get_raw_query: validating substitution rejected conditions: %s", err
                    )
                    raise ParserError("Invalid query conditions") from err
            return sql
        # DIVERGENCE (FEAT-103): pure-Python fallback has no injection
        # validation and ignores cond_definition entirely — type hints
        # (e.g. "array") only take effect via the Rust path. Accepted
        # because the Rust extension is required in all supported
        # deployments; replicating context-aware validation in pure Python
        # would duplicate the security-critical logic in two places.
        conditions = {**self.replacement, **(self._conditions or {})}
        return query.format_map(
            defaultdict(str, SafeDict(**conditions))
        )

    async def columns(self):
        """Return the columns (fields) involved on the query (when possible).
        """
        raise NotImplementedError(
            f"Columns not implemented for {self.__class__.__name__}"
        )

    async def query(self):
        """Run a query on the Data Provider.
        """
        error = None
        ensure_sql_writable(self._query, source=self.__class__.__name__)
        try:
            async with await self._connection.connection() as conn:
                result, error = await conn.query(self._query)
            if error:
                return [result, error]
            if not is_empty(result):
                # check if return a dataframe instead
                self._result = result
                return [self._result, error]
            else:
                raise self.NotFound(
                    'QS: Empty Result'
                )
        except (DataNotFound, NoDataFound) as ex:
            raise self.NotFound(
                f'QS: Empty Result: {ex}'
            ) from ex
        except (ProviderError, DriverError) as ex:
            raise QueryException(
                f"Query Error: {ex}"
            ) from ex
        except Exception as err:
            self._logger.exception(err, stack_info=False)
            raise self.Error(
                "Query: Uncaught Error",
                exception=err,
                code=406
            ) from err

    async def close(self):
        try:
            await self._connection.close()
        except Exception:  # pylint: disable=W0703
            pass
