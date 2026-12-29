"""Read-only OData v4 front-end over the qsurl IR (FEAT-188)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT

from .. import conf
from ..auth import ResourceType
from ..conf import QS_DESCRIBE_COLUMNS_TIMEOUT
from ..exceptions import DataNotFound, QueryAccessDenied, QueryException, UserFilterDenied
from ..odata import payload
from ..odata.credentials import (
    AUTH_MECHANISM_ENTRA,
    ENTRA_AVAILABLE,
    ODataIdentity,
    bind_identity,
    opt_in,
)
from ..odata.csdl import build_metadata, build_service_document
from ..odata.errors import ODataError
from ..odata.parser import parse_query_options
from ..odata.schema import EntitySchema, SchemaAccess, SchemaResolver
from ..qsurl import QSUrlError
from ..qsurl import capabilities as caps
from ..qsurl.translate import split
from ..queries.describe import extract_placeholders
from ..queries.qs import QS
from ..tenant_errors import TenantError
from ..tenants import LoadedDefinition
from .qsurl import QSUrlService

_NOT_FOUND = "Entity set not found."

_FILTER_CAPABILITIES: frozenset[str] = frozenset(
    {caps.FILTER, caps.IN_LIST, caps.NULL_CHECK, caps.TEXT_MATCH, caps.RANGE}
)
_SQL_TOKENS = re.compile(
    r"'(?:[^']|'')*'|\"[^\"]*\"|`[^`]*`|--[^\n]*|/\*.*?\*/|(?P<open>\()|(?P<close>\))|(?P<order>\border\s+by\b)",
    re.IGNORECASE | re.DOTALL,
)
# What `SQLParser.order_by` sees: it skips single-quoted strings only, so comments and quoted identifiers count.
_PARSER_TOKENS = re.compile(
    r"'(?:[^']|'')*'|(?P<open>\()|(?P<close>\))|(?P<order>(?<![a-z0-9])order by(?![a-z0-9]))",
    re.IGNORECASE,
)
_ORDER_CAPABILITIES: frozenset[str] = frozenset({caps.SORT, caps.LIMIT, caps.OFFSET})


def _has_outer_order(sql: str, tokens: re.Pattern[str]) -> bool:
    """Return whether ``tokens`` finds an ``ORDER BY`` outside every parenthesis."""
    depth = 0
    for token in tokens.finditer(sql):
        if token["open"]:
            depth += 1
        elif token["close"]:
            depth -= 1
        elif token["order"] and depth == 0:
            return True
    return False


def _has_own_order(runtime: Any) -> bool:
    """Return whether the requested order cannot safely be pushed into the definition's query.

    True when the definition orders its own result, or when the parser would take some other text
    for an outer ``ORDER BY`` and extend it.
    """
    if (getattr(runtime, "conditions", None) or {}).get("order_by"):
        return True
    sql = str(getattr(runtime, "query_raw", "") or "")
    return any(_has_outer_order(sql, tokens) for tokens in (_SQL_TOKENS, _PARSER_TOKENS))


class ODataService(QSUrlService):
    """OData service document, $metadata and entity-set reads."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Create the handler with its own schema resolver."""
        super().__init__(*args, **kwargs)
        self.resolver = SchemaResolver(ttl=conf.ODATA_SCHEMA_CACHE_TTL, logger=self.logger)

    def _fail(self, request: web.Request, err: Exception) -> web.Response:
        """Map any failure to an OData error response.

        Unexpected causes are logged and never returned to the client.

        Args:
            request: The current request.
            err: The caught failure.

        Returns:
            The OData error response.

        Raises:
            web.HTTPUnauthorized: Re-raised for the challenge middleware.
            web.HTTPForbidden: Re-raised for the challenge middleware.
        """
        if isinstance(err, ODataError):
            return payload.error_response(err)
        if isinstance(err, QSUrlError):
            return payload.error_response(ODataError.from_qsurl(err))
        if isinstance(err, (web.HTTPNotFound, QueryAccessDenied)):
            return payload.error_response(ODataError("not_found", _NOT_FOUND))
        if isinstance(err, UserFilterDenied):
            return payload.error_response(ODataError("forbidden", "Forbidden"))
        if isinstance(err, TenantError) and err.code == 503:
            self.logger.error("OData definition store unavailable: %s", err.error_code)
            return payload.error_response(ODataError("unavailable", "Service Unavailable"))
        if isinstance(err, (web.HTTPUnauthorized, web.HTTPForbidden)):
            raise err
        self.logger.error("OData request failed: %s", type(err).__name__, exc_info=err)
        request["qs_execution_error"] = True
        return payload.error_response(ODataError("execution", "The query could not be executed."))

    async def _authenticate(self, request: web.Request) -> ODataIdentity:
        """Load the session when the mechanism needs one and bind the verified caller.

        A key or Entra caller never loads a session. A bearer is refused when the loaded
        session belongs to another user than the token owner.

        Raises:
            web.HTTPUnauthorized: The caller cannot be identified.
            web.HTTPForbidden: A keyed request without PBAC.
        """
        mechanism = request.get(AUTH_MECHANISM_KEY)
        entra = ENTRA_AVAILABLE and mechanism == AUTH_MECHANISM_ENTRA
        if mechanism != AUTH_MECHANISM_APIKEY and not entra and "X-API-KEY" not in request.headers:
            session = await self._get_user_session(request)
            if request.headers.get("Authorization", "").lower().startswith("bearer "):
                self._check_bearer_owner(request, session)
        return bind_identity(request)

    @staticmethod
    def _check_bearer_owner(request: web.Request, session: Any) -> None:
        """Require the loaded session to belong to the owner of the bearer token.

        Raises:
            web.HTTPUnauthorized: The owner or the session user is unknown, or they differ.
        """

        def user_of(data: Any) -> Any:
            """Return the user id of a session or token payload, or None."""
            if not isinstance(data, Mapping):
                return None
            claims = data.get(AUTH_SESSION_OBJECT, data.get("userinfo", data))
            user_id = claims.get("user_id") if isinstance(claims, Mapping) else None
            return user_id or data.get("user_id")

        owner = user_of(request.get("userdata"))
        user = user_of(session)
        if not owner or not user or str(owner) != str(user):
            raise web.HTTPUnauthorized()

    @staticmethod
    def _pushdown_limits(
        definition: LoadedDefinition, capabilities: frozenset[str]
    ) -> tuple[frozenset[str], frozenset[str]]:
        """Keep client filters out of the places where the definition has its own.

        A pushed filter replaces ``filtering`` and can overwrite a per-user predicate, and a
        column named like a template placeholder or a fixed condition is substituted into it.

        Returns:
            The capabilities to push down with, and the columns to filter in memory.
        """
        runtime = getattr(definition, "runtime", None)
        if getattr(runtime, "filtering", None) or getattr(runtime, "user_filtering", False):
            capabilities = capabilities - _FILTER_CAPABILITIES
        if _has_own_order(runtime):
            capabilities = capabilities - _ORDER_CAPABILITIES
        names, _ = extract_placeholders(str(getattr(runtime, "query_raw", "") or ""))
        columns = set(names or [])
        for attribute in ("conditions", "filter_options"):
            columns.update(getattr(runtime, attribute, None) or {})
        return capabilities, frozenset(columns)

    async def _enforce_source_pbac(self, request: web.Request, query: QS) -> tuple[Any, Any]:
        """Enforce ``datasource:use`` and ``driver:use`` on a built query.

        Returns:
            The datasource and driver names, when the query reports them.

        Raises:
            web.HTTPNotFound: The caller may not use the datasource or the driver.
        """
        datasource = getattr(getattr(getattr(query, "_qs", None), "_definition", None), "provider", None)
        driver = getattr(getattr(query, "_provider", None), "driver", None)
        await self._enforce_pbac(
            request,
            resource_type=ResourceType.DATASOURCE,
            resource_name=datasource or "db",
            action="datasource:use",
        )
        await self._enforce_pbac(
            request,
            resource_type=ResourceType.DRIVER,
            resource_name=driver or "db",
            action="driver:use",
        )
        return datasource, driver

    async def _provider_access(
        self, request: web.Request, definition: LoadedDefinition, identity: ODataIdentity
    ) -> SchemaAccess:
        """Resolve the definition's provider and enforce ``datasource:use`` and ``driver:use``.

        A provider that cannot be built raises, after the probe is closed.

        Args:
            request: The current request.
            definition: The stored definition to resolve.
            identity: The verified caller.

        Returns:
            Whether access is allowed, the provider's capabilities, and the cache scope when
            datasource and driver are known.
        """
        query = QS(
            slug=definition.identity.slug,
            conditions={},
            request=request,
            tenant=None,
            definition=definition,
            lazy=True,
        )
        try:
            await asyncio.wait_for(query.build_provider(), QS_DESCRIBE_COLUMNS_TIMEOUT)
            try:
                datasource, driver = await self._enforce_source_pbac(request, query)
            except web.HTTPNotFound:
                return SchemaAccess(False)
            provider = query._qs  # pylint: disable=protected-access
            capabilities, residual_scan = provider.capabilities, provider.residual_scan
        finally:
            try:
                await query.close()
            except Exception:  # pylint: disable=W0703
                self.logger.warning("Failed to close OData authorization probe for %r", definition.identity.slug)
        scope = None
        if datasource and driver:
            scope = json.dumps([str(identity.user_id), str(datasource), str(driver)])
        return SchemaAccess(True, scope, capabilities, residual_scan)

    async def _visible_schemas(self, request: web.Request) -> list[EntitySchema]:
        """Return the schemas of the entity sets the caller may execute."""
        identity = await self._authenticate(request)

        async def authorize(definition: LoadedDefinition) -> SchemaAccess:
            """Omit, rather than fail discovery on, a slug whose provider cannot be resolved."""
            try:
                return await self._provider_access(request, definition, identity)
            except Exception:  # pylint: disable=W0703
                self.logger.warning(
                    "Omitting OData slug %r: provider resolution failed", definition.identity.slug, exc_info=True
                )
                return SchemaAccess(False)

        return await self.resolver.visible(request, request["user_session"], authorize=authorize)

    async def service_document(self, request: web.Request) -> web.Response:
        """Entity sets the caller may execute."""
        try:
            schemas = await self._visible_schemas(request)
            return payload.json_response(build_service_document(schemas, base_url=conf.ODATA_BASE_URL))
        except Exception as err:  # noqa: BLE001 - every failure leaves as an OData body
            return self._fail(request, err)

    async def metadata(self, request: web.Request) -> web.Response:
        """CSDL for the same entity sets, application/xml with the OData-Version header."""
        try:
            schemas = await self._visible_schemas(request)
            return web.Response(
                body=build_metadata(schemas, namespace=conf.ODATA_NAMESPACE),
                headers={**payload.ODATA_HEADERS, "Content-Type": "application/xml;charset=utf-8"},
            )
        except Exception as err:  # noqa: BLE001 - every failure leaves as an OData body
            return self._fail(request, err)

    async def entity_set(self, request: web.Request) -> web.Response:
        """One page of an entity set (step order fixed in the task Scope)."""
        query = None
        try:
            identity = await self._authenticate(request)
            definition = await self.resolver.resolve_definition(
                request, request["user_session"], request.match_info["entity_set"]
            )
            slug = definition.identity.slug
            await self._enforce_slug_execute(request, slug, None)
            request["qs_definition"] = definition
            request["qs_odata_slug"] = slug
            access = await self._provider_access(request, definition, identity)
            if not access.allowed:
                raise ODataError("not_found", _NOT_FOUND)
            schema = await self.resolver.get(request, definition, cache_scope=access.cache_scope)

            ir = parse_query_options(schema, request.query)
            select = ir.pop("select")
            token = ir.pop("skiptoken")
            order = payload.effective_order(schema, [(key["column"], key["order"] == "desc") for key in ir["sort"]])
            returned = 0
            if token is not None:
                returned = payload.decode_skiptoken(token, schema, request.query, order)
            top = ir["limit"]
            offset, emit, fetch = payload.page_window(top, ir["offset"] or 0, returned, conf.ODATA_PAGE_SIZE)

            rows: list = []
            if emit:
                ir["sort"] = [{"column": column, "order": "desc" if desc else "asc"} for column, desc in order]
                ir["limit"], ir["offset"] = fetch, offset
                pushable, residual_columns = self._pushdown_limits(definition, access.capabilities)
                conditions, plan = split(
                    ir,
                    pushable,
                    residual_scan=access.residual_scan,
                    strict_literals=True,
                    residual_columns=residual_columns,
                )
                self.logger.debug(
                    "OData slug=%s options=%s pushdown=%s residual=%s",
                    slug,
                    sorted(name for name in request.query if name.startswith("$")),
                    sorted(conditions),
                    not plan.is_empty(),
                )
                query = await self.get_source(
                    request, slug, conditions, tenant=None, definition=definition, residual=plan
                )
                # Authorize the object that runs, not only the earlier probe (spec §2 step 5).
                await query.build_provider()
                try:
                    await self._enforce_source_pbac(request, query)
                except web.HTTPNotFound as err:
                    raise ODataError("not_found", _NOT_FOUND) from err
                rows = await self._rows(query)

            page = rows[:emit]
            link = None
            seen = returned + len(page)
            if len(rows) > emit and page and (top is None or seen < top):
                next_token = payload.encode_skiptoken(seen, schema, request.query, order)
                link = payload.next_link(conf.ODATA_BASE_URL, schema, request.query, next_token)
            body = payload.build_collection(
                page,
                schema,
                base_url=conf.ODATA_BASE_URL,
                select=select,
                first_rowid=offset,
                next_link=link,
            )
            return payload.json_response(body)
        except Exception as err:  # noqa: BLE001 - every failure leaves as an OData body
            return self._fail(request, err)
        finally:
            if query is not None:
                await query.close()

    @staticmethod
    async def _rows(query: QS) -> list:
        """Execute the query; no data is an empty list, and a partial result is never returned.

        Raises:
            QueryException: The provider reported a failure.
        """
        try:
            rows, error = await query.query(output_format="iter")
        except DataNotFound:
            return []
        if isinstance(error, DataNotFound):
            return []
        if error:
            raise QueryException(f"Provider returned an error: {error}")
        return list(rows or [])

    async def count(self, request: web.Request) -> web.Response:
        """501 with an OData error body."""
        return payload.error_response(ODataError("unsupported", "$count is not supported", target="$count"))

    service_document = opt_in(service_document)
    metadata = opt_in(metadata)
    entity_set = opt_in(entity_set)
