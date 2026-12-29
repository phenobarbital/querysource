"""Entity-set eligibility, visibility and typed schemas for the OData front-end."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import web
from asyncdb.exceptions import DriverError, ProviderError
from datamodel.exceptions import ValidationError
from pydantic import BaseModel

from ..auth.slug_visibility import (
    DescribeStore,
    build_program_predicate,
    filter_visible,
    legacy_store,
    resolve_principal,
)
from ..conf import QS_DESCRIBE_COLUMNS_TIMEOUT
from ..exceptions import QueryAccessDenied, QueryException, UserFilterDenied
from ..providers.abstract import BaseProvider
from ..providers.mysql import mysqlProvider
from ..providers.scylladb import scylladbProvider
from ..providers.sql import sqlProvider
from ..providers.sqlserver import sqlserverProvider
from ..queries.describe import RESERVED_PLACEHOLDERS, extract_placeholders
from ..queries.qs import QS
from ..tenant_errors import TenantError
from ..tenants import LoadedDefinition, QueryIdentity, QueryStore, quote_identifier
from .edm import EDM_STRING, EDM_TYPES, edm_type
from .errors import ODataError

IDENT_RE: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ROWID = "__rowid"
EXTERNAL_PROVIDERS = frozenset({"multi", "semantic", "http", "rest"})
_DECLARED_TYPES = frozenset({EDM_STRING, *EDM_TYPES.values()})
_NOT_FOUND = "Entity set not found."


class EdmProperty(BaseModel, frozen=True):
    """One CSDL property."""

    name: str
    column: str
    edm_type: str
    nullable: bool = True
    precision: int | None = None
    scale: int | None = None
    virtual: bool = False


class EntitySchema(BaseModel, frozen=True):
    """Typed schema of one exposed slug at one definition revision."""

    entity_set: str
    slug: str
    properties: tuple[EdmProperty, ...]
    key: tuple[str, ...]
    stable_order: tuple[str, ...] = ()
    partition_column: str | None = None
    timezone: str = "UTC"
    revision: str
    source: Literal["declared", "prepare"]

    def property(self, name: str) -> EdmProperty | None:
        """Return the property with this OData name, or None."""
        return next((prop for prop in self.properties if prop.name == name), None)


def odata_attributes(attributes: dict | None) -> dict | None:
    """Return the OData attributes only when explicitly enabled."""
    odata = attributes.get("odata") if isinstance(attributes, dict) else None
    return odata if isinstance(odata, dict) and odata.get("enabled") is True else None


def entity_set_name(slug: str, odata: dict) -> str:
    """Validate a declared name or derive a simple identifier from the slug."""
    if "name" in odata:
        name = odata["name"]
    else:
        name = re.sub(r"[^A-Za-z0-9_]", "_", slug)
        if name and name[0].isdigit():
            name = f"_{name}"
    if not isinstance(name, str) or not IDENT_RE.fullmatch(name):
        raise ODataError("schema", f"Invalid entity-set name for slug {slug!r}.")
    return name


def _order_columns(odata: dict, field: str, slug: str) -> tuple[str, ...]:
    """Read an optional ordering declaration with distinct property names."""
    if field not in odata:
        return ()
    names = odata[field]
    if (
        not isinstance(names, list)
        or not names
        or any(not isinstance(name, str) for name in names)
        or len(set(names)) != len(names)
    ):
        raise ODataError("schema", f"Slug {slug!r} has an invalid {field} declaration.")
    return tuple(names)


def build_schema(entity_set: str, slug: str, revision: str, odata: dict, described: list[dict] | None) -> EntitySchema:
    """Build and validate the schema from declared columns or from described ones.

    Raises:
        ODataError: A schema error naming the slug and the reason.
    """
    if not IDENT_RE.fullmatch(entity_set):
        raise ODataError("schema", f"Invalid entity-set name for slug {slug!r}.")
    source: Literal["declared", "prepare"] = "declared" if "columns" in odata else "prepare"
    columns = odata["columns"] if source == "declared" else described
    if not isinstance(columns, list) or not columns:
        raise ODataError("schema", f"Slug {slug!r} has no typed columns.")

    key = _order_columns(odata, "key", slug)
    stable_order = _order_columns(odata, "stable_order", slug) or key
    ordered = set(key + stable_order)
    if not ordered:
        raise ODataError("schema", f"Slug {slug!r} requires a key or stable_order.")

    properties: dict[str, EdmProperty] = {}
    for column in columns:
        name = column.get("name") if isinstance(column, dict) else None
        if not isinstance(name, str) or not IDENT_RE.fullmatch(name):
            raise ODataError("schema", f"Slug {slug!r} has an invalid column identifier.")
        if name == ROWID or name in properties:
            raise ODataError("schema", f"Slug {slug!r} has a reserved or duplicate column {name!r}.")

        column_type = column.get("type")
        if not isinstance(column_type, str) or not column_type.strip():
            raise ODataError("schema", f"Slug {slug!r} has an untyped column {name!r}.")
        if source == "declared" and column_type not in _DECLARED_TYPES:
            raise ODataError("schema", f"Slug {slug!r} has an invalid Edm type for {name!r}.")
        primitive = column_type if source == "declared" else edm_type(column_type)

        nullable = column.get("nullable", source == "declared" or name not in ordered)
        if not isinstance(nullable, bool):
            raise ODataError("schema", f"Slug {slug!r} has invalid nullability for {name!r}.")
        if name in ordered and (nullable or primitive == "Edm.Binary"):
            raise ODataError("schema", f"Slug {slug!r} requires a non-nullable, sortable column for {name!r}.")

        precision = column.get("precision", 6 if primitive == "Edm.DateTimeOffset" else None)
        scale = column.get("scale")
        for facet in (precision, scale):
            if facet is not None and (type(facet) is not int or facet < 0):
                raise ODataError("schema", f"Slug {slug!r} has an invalid precision or scale for {name!r}.")
        properties[name] = EdmProperty(
            name=name, column=name, edm_type=primitive, nullable=nullable, precision=precision, scale=scale
        )

    if ordered.difference(properties):
        raise ODataError("schema", f"Slug {slug!r} orders by a missing column.")

    timezone = odata.get("timezone", "UTC")
    try:
        ZoneInfo(timezone)
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        raise ODataError("schema", f"Slug {slug!r} has an invalid time zone.") from None

    if not key:
        key = (ROWID,)
        properties[ROWID] = EdmProperty(name=ROWID, column=ROWID, edm_type="Edm.Int64", nullable=False, virtual=True)

    partition_column = odata.get("partition_column")
    if "partition_column" in odata:
        partition = properties.get(partition_column) if isinstance(partition_column, str) else None
        if partition is None or partition.edm_type not in {"Edm.Date", "Edm.DateTimeOffset"}:
            raise ODataError("schema", f"Slug {slug!r} requires a date or timestamp partition column.")
        name = f"{partition_column}_date"
        if name in properties:
            raise ODataError("schema", f"Slug {slug!r} already has the virtual partition column {name!r}.")
        properties[name] = EdmProperty(
            name=name, column=partition.column, edm_type="Edm.Date", nullable=partition.nullable, virtual=True
        )

    return EntitySchema(
        entity_set=entity_set,
        slug=slug,
        properties=tuple(properties.values()),
        key=key,
        stable_order=stable_order,
        partition_column=partition_column,
        timezone=timezone,
        revision=revision,
        source=source,
    )


@dataclass(frozen=True)
class SchemaAccess:
    """Answer of the handler's provider authorization for one definition."""

    allowed: bool
    cache_scope: str | None = None


Authorizer = Callable[[LoadedDefinition], Awaitable[SchemaAccess]]


def _candidate_attributes(definition: LoadedDefinition) -> dict | None:
    """Return the OData attributes for eligible stored definitions without probing a provider."""
    model = definition.runtime
    if model.is_raw or model.provider in EXTERNAL_PROVIDERS or not (model.query_raw or "").strip():
        return None
    return odata_attributes(model.attributes)


class SchemaResolver:
    """Entity-set listing and schema resolution for the default store."""

    def __init__(self, *, ttl: int, logger: logging.Logger) -> None:
        """Configure the lifetime of successful schema resolutions."""
        self.ttl = ttl
        self.logger = logger
        self._cache: dict[tuple[QueryStore, str, str, str], tuple[float, EntitySchema]] = {}

    async def _visible_definitions(self, request: web.Request, session: Any | None) -> dict[str, LoadedDefinition]:
        """Resolve the default store and apply global collisions, then caller visibility."""
        principal = await resolve_principal(request, session)
        repo = await request.app["qs_connection"].get_definition_repository()
        store = repo.registry.resolve(None)
        table = f"{quote_identifier(store.schema)}.{quote_identifier(store.table)}"
        sql = (
            f'SELECT "query_slug" FROM {table} '
            """WHERE "attributes"->'odata'->'enabled' = to_jsonb($1::boolean) ORDER BY "query_slug" """
        )
        async with await repo.connection_factory() as conn:
            rows = await conn.fetch_all(sql, True)

        by_name: dict[str, list[LoadedDefinition]] = {}
        for row in rows or []:
            slug = row["query_slug"]
            try:
                definition = await repo.get(QueryIdentity(store=store, slug=slug))
            except TenantError as err:
                if err.error_code != "query_not_found":
                    raise
                continue
            except ValidationError:
                self.logger.warning("Omitting invalid stored definition for slug %r", slug)
                continue
            odata = _candidate_attributes(definition)
            if odata is None:
                continue
            try:
                name = entity_set_name(slug, odata)
            except ODataError as err:
                self.logger.warning("%s", err.message)
                continue
            matches = by_name.setdefault(name, [])
            for previous in matches:
                self.logger.warning(
                    "OData entity set %r collides for slugs %r and %r", name, previous.identity.slug, slug
                )
            matches.append(definition)

        candidates = {
            matches[0].identity.slug: (name, matches[0]) for name, matches in by_name.items() if len(matches) == 1
        }
        if not candidates:
            return {}

        describe_store = (
            legacy_store()
            if store.has_program_slug
            else DescribeStore(schema=store.schema, table=store.table, has_program_slug=False, tenant=store.schema)
        )
        predicate = build_program_predicate(principal, describe_store, param_index=2)
        if predicate.deny_all:
            return {}
        if predicate.sql:
            program_sql = (
                f'SELECT "query_slug", "program_slug" FROM {table} '
                f'WHERE "query_slug" = ANY($1::text[]) AND ({predicate.sql})'
            )
            async with await repo.connection_factory() as conn:
                rows = await conn.fetch_all(program_sql, list(candidates), *predicate.args)
            # A program change between repository loading and the SQL check invalidates the snapshot.
            candidates = {
                row["query_slug"]: candidates[row["query_slug"]]
                for row in rows or []
                if row["program_slug"] == candidates[row["query_slug"]][1].runtime.program_slug
            }

        allowed = await filter_visible(request, principal, candidates, "slug:execute")
        return dict(candidates[slug] for slug in allowed)

    async def visible(self, request: web.Request, session: Any | None, *, authorize: Authorizer) -> list[EntitySchema]:
        """Return caller-authorized schemas ordered by entity-set name."""
        definitions = await self._visible_definitions(request, session)
        schemas = []
        for name in sorted(definitions):
            definition = definitions[name]
            access = await authorize(definition)
            if not access.allowed:
                continue
            try:
                schemas.append(await self.get(request, definition, cache_scope=access.cache_scope))
            except ODataError as err:
                self.logger.warning("Omitting OData schema for slug %r: %s", definition.identity.slug, err.message)
            except (QueryAccessDenied, UserFilterDenied):
                self.logger.info("Omitting OData schema for slug %r: access denied", definition.identity.slug)
        return schemas

    async def resolve_definition(self, request: web.Request, session: Any, entity_set: str) -> LoadedDefinition:
        """Resolve an eligible name after collision, program and slug checks."""
        definitions = await self._visible_definitions(request, session)
        if entity_set not in definitions:
            raise ODataError("not_found", _NOT_FOUND)
        return definitions[entity_set]

    async def get(
        self, request: web.Request, definition: LoadedDefinition, *, cache_scope: str | None = None
    ) -> EntitySchema:
        """Resolve a schema after provider authorization, reusing successful eligible cache entries."""
        odata = _candidate_attributes(definition)
        if odata is None:
            raise ODataError("not_found", _NOT_FOUND)
        store, slug = definition.identity.store, definition.identity.slug
        name = entity_set_name(slug, odata)
        key = None
        if "columns" in odata:
            key = (store, slug, definition.revision, "")
        elif cache_scope:
            key = (store, slug, definition.revision, cache_scope)
        if key is not None:
            cached = self._cache.get(key)
            if cached is not None and time.monotonic() - cached[0] < self.ttl:
                return cached[1]

        described = await self._describe(request, definition)
        schema = build_schema(name, slug, definition.revision, odata, described)
        if key is not None and self.ttl > 0:
            now = time.monotonic()
            for cache_key, (created, _) in list(self._cache.items()):
                if now - created >= self.ttl:
                    del self._cache[cache_key]
            self._cache[key] = (now, schema)
        return schema

    async def _describe(self, request: web.Request, definition: LoadedDefinition) -> list[dict]:
        """Check the rendered provider and prepare columns only when necessary and supported."""
        qs = QS(slug=definition.identity.slug, request=request, definition=definition)
        try:
            await asyncio.wait_for(qs.build_provider(), QS_DESCRIBE_COLUMNS_TIMEOUT)
            provider = qs.get_source()
            if (
                not isinstance(provider, (sqlProvider, mysqlProvider, sqlserverProvider))
                or isinstance(provider, scylladbProvider)
                or provider.is_raw
            ):
                raise ODataError("not_found", _NOT_FOUND)
            names, _ = extract_placeholders(str(provider.get_query() or ""))
            if any(name not in RESERVED_PLACEHOLDERS for name in names or []):
                raise ODataError("schema", "The rendered query has unresolved placeholders.")
            odata = odata_attributes(definition.runtime.attributes)
            if odata is not None and "columns" in odata:
                return []
            if type(provider).describe_columns is BaseProvider.describe_columns:
                raise ODataError("schema", "The provider requires declared columns.")
            return await asyncio.wait_for(provider.describe_columns(), QS_DESCRIBE_COLUMNS_TIMEOUT)
        except (ODataError, QueryAccessDenied, UserFilterDenied):
            raise
        except (QueryException, DriverError, ProviderError, asyncio.TimeoutError) as err:
            raise ODataError("schema", f"Column description failed ({type(err).__name__}).") from err
        except Exception as err:  # drivers raise their own types; one bad slug must not break discovery
            self.logger.exception("OData schema probe failed for slug %r", definition.identity.slug)
            raise ODataError("schema", f"Column description failed ({type(err).__name__}).") from err
        finally:
            try:
                await qs.close()
            except Exception:
                self.logger.warning("Failed to close OData schema probe for slug %r", definition.identity.slug)

    def invalidate(self, slug: str | None = None) -> None:
        """Drop the cached schemas of one slug, or all."""
        if slug is None:
            self._cache.clear()
            return
        for key in [key for key in self._cache if key[1] == slug]:
            del self._cache[key]
