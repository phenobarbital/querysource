"""Unit tests for OData schema construction, visibility and provider probing."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import make_mocked_request

from querysource.auth.slug_visibility import Principal, PrincipalKind
from querysource.exceptions import QueryAccessDenied, UserFilterDenied
from querysource.models import QueryModel
from querysource.odata import schema
from querysource.odata.errors import ODataError
from querysource.odata.schema import SchemaAccess, SchemaResolver, build_schema, entity_set_name, odata_attributes
from querysource.tenants import LoadedDefinition, QueryIdentity, QueryStore

DECLARED = {
    "enabled": True,
    "key": ["sale_id"],
    "partition_column": "created_at",
    "timezone": "UTC",
    "columns": [
        {"name": "sale_id", "type": "Edm.Int64", "nullable": False},
        {"name": "created_at", "type": "Edm.DateTimeOffset", "precision": 6},
    ],
}
PREPARE = {"enabled": True, "key": ["sale_id"]}
STORE = QueryStore("db", "public", "queries", True, frozenset({"program_slug"}))


def definition(
    slug: str = "sales",
    *,
    odata: dict = DECLARED,
    revision: str = "r1",
    **fields: Any,
) -> LoadedDefinition:
    """Build a stored definition with a fixed revision for the resolver."""
    runtime = QueryModel(
        **{
            "query_slug": slug,
            "program_slug": "sales",
            "attributes": {"odata": odata},
            "query_raw": "SELECT sale_id, created_at FROM sales",
            **fields,
        }
    )
    return LoadedDefinition(QueryIdentity(STORE, slug), runtime, revision)


class StubStore:
    """Expose the repository's definition read, registry and connection contracts."""

    def __init__(self, definitions: list[LoadedDefinition]) -> None:
        """Index fixture data and record the scoped program query."""
        self.definitions = {item.identity.slug: item for item in definitions}
        self.registry = self
        self.program_args: tuple = ()
        self.reads = 0

    def resolve(self, tenant: str | None) -> QueryStore:
        """Return the default store only."""
        assert tenant is None
        return STORE

    async def odata_enabled(self, store: QueryStore) -> tuple[LoadedDefinition, ...]:
        """Return the same detached definitions used in assertions."""
        assert store == STORE
        self.reads += 1
        return tuple(
            item for item in self.definitions.values() if odata_attributes(item.runtime.attributes) is not None
        )

    async def program_rows(self, store: QueryStore, slugs: list[str], predicate_sql: str, args: tuple) -> list:
        """Run the program predicate through the stub connection."""
        sql = f'SELECT 1 WHERE "query_slug" = ANY($1::text[]) AND ({predicate_sql})'
        return await self.fetch_all(sql, slugs, *args)

    async def connection_factory(self) -> AbstractAsyncContextManager[StubStore]:
        """Provide a stub metadata connection."""
        return self._connection()

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[StubStore]:
        """Yield the stub while the connection is in use."""
        yield self

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        """Return the slugs matching the program predicate."""
        assert '"query_slug" = ANY($1::text[])' in sql
        assert 'lower("program_slug") = ANY($2::text[])' in sql
        self.program_args = args
        slugs, programs = args
        return [
            {"query_slug": slug, "program_slug": item.runtime.program_slug}
            for slug, item in self.definitions.items()
            if slug in slugs and item.runtime.program_slug.lower() in programs
        ]


@pytest.fixture
def resolver() -> SchemaResolver:
    """Return a real resolver with its own cache."""
    return SchemaResolver(ttl=10, logger=logging.getLogger(__name__))


def discovery_request(
    monkeypatch: pytest.MonkeyPatch, definitions: list[LoadedDefinition]
) -> tuple[Any, StubStore, AsyncMock]:
    """Mock the project repository entry point and the PBAC slug check."""
    store = StubStore(definitions)
    connection = SimpleNamespace(get_definition_repository=AsyncMock(return_value=store))
    request = make_mocked_request("GET", "/odata", app={"qs_connection": connection})
    principal = Principal(PrincipalKind.PROGRAMS, programs=("sales",))
    monkeypatch.setattr(schema, "resolve_principal", AsyncMock(return_value=principal))
    filter_slugs = AsyncMock(side_effect=lambda request, principal, slugs, action: list(slugs))
    monkeypatch.setattr(schema, "filter_visible", filter_slugs)
    return request, store, filter_slugs


class PreparedProvider(schema.sqlProvider):
    """SQL provider with a typed prepare and no real connection."""

    def __init__(self, query: str = "SELECT sale_id FROM sales") -> None:
        """Track prepare calls and supply a rendered query."""
        self._query = query
        self.is_raw = False
        self.prepares = 0

    async def describe_columns(self) -> list[dict]:
        """Return one typed field."""
        self.prepares += 1
        return [{"name": "sale_id", "type": "bigint"}]


def install_probe(
    monkeypatch: pytest.MonkeyPatch, provider: Any, *, build_failure: Exception | None = None
) -> tuple[list[LoadedDefinition], AsyncMock]:
    """Substitute the provider behind QS and track its authorized definitions and cleanup."""
    definitions = []
    closer = AsyncMock()

    def make_qs(*, slug: str, request: Any, definition: LoadedDefinition) -> SimpleNamespace:
        """Return a probe for the exact loaded definition."""
        assert slug == definition.identity.slug
        definitions.append(definition)
        return SimpleNamespace(
            build_provider=AsyncMock(side_effect=build_failure),
            get_source=lambda: provider,
            close=closer,
        )

    monkeypatch.setattr(schema, "QS", make_qs)
    return definitions, closer


@pytest.mark.parametrize("flag", [None, False, "true", 1, {}])
def test_opt_in_is_strict(flag: Any) -> None:
    """Reject truthy and malformed opt-in values."""
    assert odata_attributes({"odata": {"enabled": flag}}) is None


def test_odata_explicit_opt_in() -> None:
    """Require the boolean true nested inside two dictionaries."""
    assert odata_attributes({"odata": DECLARED}) is DECLARED
    assert odata_attributes({"odata": {}}) is None
    assert odata_attributes({"odata": True}) is None
    assert odata_attributes(None) is None
    assert entity_set_name("12-sales café", {}) == "_12_sales_caf_"
    with pytest.raises(ODataError, match="Invalid entity-set name"):
        entity_set_name("sales", {"name": "Sales\n"})


@pytest.mark.asyncio
async def test_schema_declared_wins(resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check actual eligibility once and skip preparing a declared schema."""
    provider = PreparedProvider()
    seen, closer = install_probe(monkeypatch, provider)
    loaded = definition()
    request = make_mocked_request("GET", "/odata")
    result = await resolver.get(request, loaded, cache_scope="first")
    assert result.source == "declared"
    assert result.key == result.stable_order == ("sale_id",)
    partition = result.property("created_at_date")
    assert partition is not None and partition.virtual and partition.column == "created_at"
    assert await resolver.get(request, loaded, cache_scope="second") is result
    assert provider.prepares == 0
    assert seen == [loaded]
    closer.assert_awaited_once()
    declared = build_schema("Sales", "sales", "r1", DECLARED, [{"name": "wrong", "type": None}])
    assert declared == result.model_copy(update={"entity_set": "Sales"})


@pytest.mark.asyncio
async def test_schema_prepare_requires_types(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Omit and log a schema whose prepare supplies an untyped column."""
    loaded = definition(odata=PREPARE)
    request, _, _ = discovery_request(monkeypatch, [loaded])
    describe = AsyncMock(return_value=[{"name": "sale_id", "type": None}])
    monkeypatch.setattr(resolver, "_describe", describe)
    authorize = AsyncMock(return_value=SchemaAccess(True, "scope"))
    assert await resolver.visible(request, None, authorize=authorize) == []
    assert "untyped column" in caplog.text
    describe.return_value = [{"name": "sale_id", "type": "bigint"}]
    [result] = await resolver.visible(request, None, authorize=authorize)
    key = result.property("sale_id")
    assert key is not None and not key.nullable and key.edm_type == "Edm.Int64"
    assert describe.await_count == 2


@pytest.mark.asyncio
async def test_schema_name_collision(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A hidden program's definition still collides before caller filtering."""
    definitions = [
        definition("my-sales"),
        definition("my_sales", program_slug="finance"),
        definition("sales"),
        definition("finance", program_slug="finance"),
    ]
    request, store, filter_slugs = discovery_request(monkeypatch, definitions)
    describe = AsyncMock(side_effect=AssertionError("lookup must not probe a provider"))
    monkeypatch.setattr(resolver, "_describe", describe)
    with pytest.raises(ODataError) as collision:
        await resolver.resolve_definition(request, None, "my_sales")
    assert collision.value.kind == "not_found"
    assert caplog.text.count("collides") == 1
    assert store.program_args == (["sales", "finance"], ["default", "sales"])
    with pytest.raises(ODataError) as hidden:
        await resolver.resolve_definition(request, None, "finance")
    assert hidden.value.message == collision.value.message
    assert await resolver.resolve_definition(request, None, "sales") is definitions[2]
    assert filter_slugs.await_args.args[3:] == ("slug:execute",)
    assert not filter_slugs.await_args.kwargs
    describe.assert_not_awaited()


@pytest.mark.asyncio
async def test_schema_cache_ttl(resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bound cache reuse by scope, revision, TTL and explicit invalidation."""
    now = 100.0
    monkeypatch.setattr(schema, "time", SimpleNamespace(monotonic=lambda: now))
    provider = PreparedProvider()
    _, closer = install_probe(monkeypatch, provider)
    request = make_mocked_request("GET", "/odata")
    loaded = definition(odata=PREPARE)
    initial = await resolver.get(request, loaded, cache_scope="first")
    assert await resolver.get(request, loaded, cache_scope="first") is initial
    assert await resolver.get(request, loaded, cache_scope="second") is not initial
    assert await resolver.get(request, loaded) is not initial
    assert await resolver.get(request, loaded, cache_scope="") is not initial
    changed = definition(odata=PREPARE, revision="r2")
    assert await resolver.get(request, changed, cache_scope="first") is not initial
    assert provider.prepares == 5
    now += resolver.ttl
    assert await resolver.get(request, loaded, cache_scope="first") is not initial
    resolver.invalidate("sales")
    assert await resolver.get(request, loaded, cache_scope="first") is not initial
    assert provider.prepares == closer.await_count == 7


@pytest.mark.asyncio
async def test_authorize_precedes_warm_cache(resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A refused caller cannot read a schema cached for a previous caller."""
    loaded = definition()
    request, _, _ = discovery_request(monkeypatch, [loaded])
    install_probe(monkeypatch, PreparedProvider())
    authorize = AsyncMock(return_value=SchemaAccess(True, "scope"))
    assert len(await resolver.visible(request, None, authorize=authorize)) == 1
    get = AsyncMock(side_effect=AssertionError("refused definitions must never reach get"))
    monkeypatch.setattr(resolver, "get", get)
    authorize.return_value = SchemaAccess(False, "scope")
    assert await resolver.visible(request, None, authorize=authorize) == []
    assert authorize.await_count == 2
    get.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        {"is_raw": True},
        {"provider": "multi"},
        {"provider": "semantic"},
        {"provider": "http"},
        {"provider": "rest"},
        {"query_raw": ""},
        {"attributes": {}},
    ],
)
async def test_odata_schema_eligibility(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch, fields: dict
) -> None:
    """Reject a stored definition before provider resolution if the candidate rules fail."""
    loaded = definition(**fields)
    request, _, _ = discovery_request(monkeypatch, [loaded])
    authorize = AsyncMock()
    with pytest.raises(ODataError) as rejected:
        await resolver.resolve_definition(request, None, "sales")
    assert rejected.value.kind == "not_found"
    assert await resolver.visible(request, None, authorize=authorize) == []
    authorize.assert_not_awaited()


@pytest.mark.asyncio
async def test_actual_provider_and_placeholder_checks(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check an authorized datasource's actual provider even for declared columns."""
    loaded = definition(provider="warehouse")
    request, _, _ = discovery_request(monkeypatch, [loaded])
    assert await resolver.resolve_definition(request, None, "sales") is loaded
    seen, closer = install_probe(monkeypatch, object())
    with pytest.raises(ODataError) as rejected:
        await resolver.get(request, loaded)
    assert rejected.value.kind == "not_found"
    assert await resolver.visible(request, None, authorize=AsyncMock(return_value=SchemaAccess(True))) == []
    assert seen == [loaded, loaded]
    assert closer.await_count == 2

    provider = PreparedProvider("SELECT sale_id FROM sales WHERE code = {code}")
    _, closer = install_probe(monkeypatch, provider)
    with pytest.raises(ODataError, match="unresolved placeholders"):
        await resolver.get(request, loaded)
    closer.assert_awaited_once()
    assert provider.prepares == 0


@pytest.mark.asyncio
async def test_provider_without_prepare_override(resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never use the base provider's query-executing describe method."""
    provider = PreparedProvider()
    inherited = AsyncMock(side_effect=AssertionError("base describe must not be called"))
    monkeypatch.setattr(schema.BaseProvider, "describe_columns", inherited)
    monkeypatch.setattr(PreparedProvider, "describe_columns", inherited)
    _, closer = install_probe(monkeypatch, provider)
    with pytest.raises(ODataError, match="requires declared columns"):
        await resolver.get(make_mocked_request("GET", "/odata"), definition(odata=PREPARE))
    inherited.assert_not_awaited()
    closer.assert_awaited_once()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"key": ["missing"]}, "missing column"),
        ({"key": ["sale_id", "sale_id"]}, "invalid key"),
        ({"key": ["created_at"]}, "non-nullable"),
        ({"timezone": "nowhere/invalid"}, "invalid time zone"),
        ({"partition_column": "sale_id"}, "date or timestamp"),
        ({"columns": [*DECLARED["columns"], {"name": "__rowid", "type": "Edm.Int64"}]}, "reserved or duplicate"),
        ({"columns": [*DECLARED["columns"], {"name": "created_at_date", "type": "Edm.Date"}]}, "virtual partition"),
        ({"columns": [*DECLARED["columns"], {"name": "bad column", "type": "Edm.String"}]}, "invalid column"),
    ],
)
def test_invalid_schema_declarations(changes: dict, message: str) -> None:
    """Reject invalid ordering, identifiers and virtual properties."""
    with pytest.raises(ODataError, match=message):
        build_schema("Sales", "sales", "r1", {**DECLARED, **changes}, None)


def test_schema_requires_order_and_appends_rowid() -> None:
    """Require a stable order and add a positional key only when needed."""
    attrs = {name: value for name, value in DECLARED.items() if name != "key"}
    with pytest.raises(ODataError, match="requires a key or stable_order"):
        build_schema("Sales", "sales", "r1", attrs, None)
    result = build_schema("Sales", "sales", "r1", {**attrs, "stable_order": ["sale_id"]}, None)
    assert result.key == ("__rowid",)
    assert result.stable_order == ("sale_id",)
    rowid = result.property("__rowid")
    assert rowid is not None and rowid.virtual and not rowid.nullable


@pytest.mark.asyncio
async def test_unexpected_driver_error_hides_only_that_set(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A driver-specific error while describing omits the set instead of failing discovery."""
    loaded = definition(odata=PREPARE)
    request, _, _ = discovery_request(monkeypatch, [loaded])
    provider = PreparedProvider()
    monkeypatch.setattr(PreparedProvider, "describe_columns", AsyncMock(side_effect=RuntimeError("driver")))
    _, closer = install_probe(monkeypatch, provider)

    assert await resolver.visible(request, None, authorize=AsyncMock(return_value=SchemaAccess(True))) == []
    closer.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("denial", ["query", "user_filter"])
async def test_schema_describe_propagates_access_denial(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch, denial: str
) -> None:
    """Keep access denials distinct so the handler can map them to client-safe statuses."""
    error = (
        QueryAccessDenied("private schema detail")
        if denial == "query"
        else UserFilterDenied("private schema detail", reason_code="private_rule", slug="sales")
    )
    request = make_mocked_request("GET", "/odata")
    _, closer = install_probe(monkeypatch, PreparedProvider(), build_failure=error)

    with pytest.raises(type(error)) as raised:
        await resolver._describe(request, definition(odata=PREPARE))

    assert raised.value is error
    closer.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("denial", ["query", "user_filter"])
async def test_schema_visible_omits_only_access_denied_set(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch, denial: str
) -> None:
    """Discovery remains successful when one otherwise eligible set is refused."""
    request, _, _ = discovery_request(
        monkeypatch, [definition("denied", odata=PREPARE), definition("allowed", odata=PREPARE)]
    )
    error = (
        QueryAccessDenied("private schema detail")
        if denial == "query"
        else UserFilterDenied("private schema detail", reason_code="private_rule", slug="denied")
    )
    describe = AsyncMock(side_effect=[[{"name": "sale_id", "type": "bigint"}], error])
    monkeypatch.setattr(resolver, "_describe", describe)

    result = await resolver.visible(request, None, authorize=AsyncMock(return_value=SchemaAccess(True)))

    assert [item.slug for item in result] == ["allowed"]
    assert describe.await_count == 2


@pytest.mark.asyncio
async def test_one_definition_read_whatever_the_published_count(
    resolver: SchemaResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing and lookup each read the store once for three published slugs."""
    request, store, _ = discovery_request(monkeypatch, [definition("one"), definition("two"), definition("three")])
    install_probe(monkeypatch, PreparedProvider())

    result = await resolver.visible(request, None, authorize=AsyncMock(return_value=SchemaAccess(True)))
    assert len(result) == 3 and store.reads == 1
    await resolver.resolve_definition(request, None, "two")
    assert store.reads == 2
