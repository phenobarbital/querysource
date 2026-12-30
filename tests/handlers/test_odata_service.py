"""ODataService: discovery, $metadata, entity-set pages, authorization and errors (FEAT-188).

The schema resolver and the residual stage are real; the definition store, the provider probes,
PBAC decisions and the query execution are stubs.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlencode, urlsplit

import pandas as pd
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from asyncdb.exceptions import UninitializedError
from navigator_auth.conf import (
    AUTH_MECHANISM_APIKEY,
    AUTH_MECHANISM_BEARER,
    AUTH_MECHANISM_COOKIE,
    AUTH_MECHANISM_KEY,
    AUTH_SESSION_OBJECT,
)

from querysource import conf
from querysource.exceptions import DataNotFound, QueryAccessDenied, UserFilterDenied
from querysource.handlers import odata as odata_module
from querysource.handlers.odata import ODataService
from querysource.models import QueryModel, QueryObject
from querysource.odata import schema as schema_module
from querysource.parsers.sql import SQLParser
from querysource.queries.qs import QS
from querysource.repositories.definitions import DefinitionRepository
from querysource.tenant_errors import TenantError
from querysource.tenants import LoadedDefinition, QueryIdentity, QueryStore

BASE_URL = "https://h.test/public/odata"
STORE = QueryStore("db", "public", "queries", True, frozenset({"program_slug"}))
CAPS = frozenset({"select", "filter", "sort", "limit", "offset", "in_list", "null_check"})
NO_SORT = CAPS - {"sort"}
ODATA = {
    "enabled": True,
    "name": "Sales",
    "key": ["sale_id"],
    "columns": [
        {"name": "sale_id", "type": "Edm.Int64", "nullable": False},
        {"name": "amount", "type": "Edm.Int64"},
        {"name": "owner", "type": "Edm.Int64"},
    ],
}
ROWS = [{"sale_id": i, "amount": i % 2, "owner": 1 if i <= 5 else 2} for i in range(1, 8)]


def definition(slug: str = "sales", *, odata: dict = ODATA, revision: str = "r1", **fields: Any) -> LoadedDefinition:
    """Build a stored definition."""
    runtime = QueryModel(
        **{
            "query_slug": slug,
            "program_slug": "sales",
            "attributes": {"odata": odata},
            "query_raw": "SELECT * FROM sales",
            **fields,
        }
    )
    return LoadedDefinition(QueryIdentity(STORE, slug), runtime, revision)


class StubStore:
    """Definition repository, registry and metadata connection."""

    def __init__(self, *definitions: LoadedDefinition) -> None:
        self.definitions = {item.identity.slug: item for item in definitions}
        self.registry = self
        self.reads = 0

    def resolve(self, tenant: str | None) -> QueryStore:
        return STORE

    async def odata_enabled(self, store: QueryStore) -> tuple[LoadedDefinition, ...]:
        self.reads += 1
        return tuple(
            item
            for _, item in sorted(self.definitions.items())
            if schema_module.odata_attributes(item.runtime.attributes) is not None
        )

    async def program_rows(self, store: QueryStore, slugs: list[str], predicate_sql: str, args: tuple) -> list:
        """Run the program predicate through the stub connection."""
        sql = f'SELECT 1 WHERE "query_slug" = ANY($1::text[]) AND ({predicate_sql})'
        return await self.fetch_all(sql, slugs, *args)

    async def connection_factory(self) -> Any:
        return self._connection()

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[StubStore]:
        yield self

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        slugs, programs = args
        return [
            {"query_slug": slug, "program_slug": item.runtime.program_slug}
            for slug, item in self.definitions.items()
            if slug in slugs and item.runtime.program_slug in programs
        ]


class PreparedProvider(schema_module.sqlProvider):
    """SQL provider with a typed prepare and no connection."""

    prepares = 0

    def __init__(self) -> None:
        self._query = "SELECT * FROM sales"
        self.is_raw = False

    async def describe_columns(self) -> list[dict]:
        type(self).prepares += 1
        return [{"name": "sale_id", "type": "bigint"}, {"name": "owner", "type": "bigint"}]


class FakeQuery:
    """Execution QS: emulates pushdown, then runs the real residual stage."""

    def __init__(self, env: Env, request: web.Request, conditions: dict, residual: Any) -> None:
        self.env, self.request, self.conditions, self._residual = env, request, conditions, residual
        self.close = AsyncMock()
        self.build_provider = AsyncMock(side_effect=env.build_provider_failure)

    async def query(self, output_format: str | None = None) -> tuple[Any, Any]:
        assert output_format == "iter"
        if self.env.failure is not None:
            raise self.env.failure
        if self.env.returned_error is not None:
            return [dict(ROWS[0])], self.env.returned_error
        data = [dict(row) for row in self.env.rows]
        if self.env.row_filtering:
            user_id = self.request["user_session"][AUTH_SESSION_OBJECT]["user_id"]
            data = [row for row in data if row["owner"] == user_id]
        for column, value in self.conditions.get("filter", {}).items():
            data = [row for row in data if row[column] == value]
        for key in reversed(self.conditions.get("ordering", [])):
            column, *direction = key.split()
            data.sort(key=lambda row: row[column], reverse=bool(direction))
        data = data[self.conditions.get("_offset", 0) :]
        if "_limit" in self.conditions:
            data = data[: self.conditions["_limit"]]
        if fields := self.conditions.get("fields"):
            data = [{name: row[name] for name in fields} for row in data]
        return QS._apply_residual(self, data), None


class ProviderProbe(SimpleNamespace):
    """Use the production cache key with the credentials resolved by the stub probe."""

    result_cache_key = QS.result_cache_key


class Env:
    """One handler over a stub store, with controllable PBAC and execution."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *definitions: LoadedDefinition) -> None:
        self.store = StubStore(*(definitions or (definition(),)))
        self.app = {"qs_connection": SimpleNamespace(get_definition_repository=AsyncMock(return_value=self.store))}
        self.rows = ROWS
        self.caps = CAPS
        self.failure: Exception | None = None
        self.returned_error: Any = None
        self.probe_failure: Exception | None = None
        self.build_provider_failure: Exception | None = None
        self.row_filtering = False
        self.denied: set[str] = set()
        self.checked: list[str] = []
        self.queries: list[FakeQuery] = []
        self.probes: list[SimpleNamespace] = []
        self.schema_probes = 0
        self.credential_scope: str | None = None

        PreparedProvider.prepares = 0
        monkeypatch.setattr(conf, "ODATA_BASE_URL", BASE_URL)
        monkeypatch.setattr(conf, "ODATA_PAGE_SIZE", 3)
        monkeypatch.setattr(odata_module, "QS", self._probe)
        monkeypatch.setattr(schema_module, "QS", self._schema_probe)

        self.service = ODataService()
        self.service._enforce_pbac = self._enforce_pbac
        self.service._enforce_sources = self._enforce_sources
        self.service.get_source = self._get_source

    def _probe(self, **kwargs: Any) -> SimpleNamespace:
        source = SimpleNamespace(
            _definition=SimpleNamespace(provider="warehouse"), capabilities=self.caps, residual_scan=True
        )
        probe = ProviderProbe(
            _definition_identity=kwargs["definition"].identity,
            _definition_revision=kwargs["definition"].revision,
            _credential_scope=self.credential_scope,
            build_provider=AsyncMock(side_effect=self.probe_failure),
            _qs=source,
            get_source=lambda: source,
            close=AsyncMock(),
        )
        self.probes.append(probe)
        return probe

    def _schema_probe(self, **kwargs: Any) -> SimpleNamespace:
        self.schema_probes += 1
        return SimpleNamespace(build_provider=AsyncMock(), get_source=PreparedProvider, close=AsyncMock())

    async def _enforce_sources(self, request: web.Request, datasources: Any, *args: Any) -> None:
        for name in datasources:
            for action in ("datasource:use", "driver:use"):
                await self._enforce_pbac(request, resource_type=None, resource_name=name, action=action)

    async def _enforce_pbac(self, request: web.Request, *, resource_type: Any, resource_name: str, action: str) -> None:
        self.checked.append(action)
        if action in self.denied:
            raise web.HTTPNotFound()

    async def _get_source(self, request: web.Request, slug: str, conditions: dict, **kwargs: Any) -> FakeQuery:
        assert kwargs["tenant"] is None
        assert kwargs["definition"] is request["qs_definition"]
        query = FakeQuery(self, request, conditions, kwargs["residual"])
        self.queries.append(query)
        return query

    def request(
        self,
        path: str = "/odata/Sales",
        *,
        entity: str = "Sales",
        user_id: int = 1,
        programs: tuple[str, ...] = ("sales",),
    ) -> web.Request:
        """Return a cookie-authenticated request with a loaded session."""
        request = make_mocked_request("GET", path, app=self.app, match_info={"entity_set": entity})
        request[AUTH_MECHANISM_KEY] = AUTH_MECHANISM_COOKIE
        request["user_session"] = {AUTH_SESSION_OBJECT: {"user_id": user_id, "programs": list(programs)}}
        return request

    async def read(self, options: dict | None = None, **kwargs: Any) -> tuple[int, dict]:
        """Read one entity-set page and decode its body."""
        path = "/odata/Sales" + (f"?{urlencode(options)}" if options else "")
        response = await self.service.entity_set(self.request(path, **kwargs))
        assert response.headers["OData-Version"] == "4.0"
        return response.status, json.loads(response.text)

    async def follow(self, link: str, **kwargs: Any) -> tuple[int, dict]:
        """Read the page addressed by a continuation link."""
        assert link.startswith(f"{BASE_URL}/Sales?")
        response = await self.service.entity_set(self.request(f"/odata/Sales?{urlsplit(link).query}", **kwargs))
        return response.status, json.loads(response.text)

    async def pages(self, options: dict) -> list[list[dict]]:
        """Read every page of a query."""
        status, body = await self.read(options)
        result = []
        while True:
            assert status == 200, body
            result.append(body["value"])
            if "@odata.nextLink" not in body:
                return result
            status, body = await self.follow(body["@odata.nextLink"])

    async def names(self, **kwargs: Any) -> list[str]:
        """Return the entity sets listed by the service document."""
        response = await self.service.service_document(self.request("/odata", **kwargs))
        assert response.status == 200, response.text
        return [item["name"] for item in json.loads(response.text)["value"]]


def test_handlers_are_marked_for_apikeys():
    service = ODataService()
    for name in ("service_document", "metadata", "entity_set"):
        assert getattr(getattr(service, name), "__allow_apikeys__", False) is True


async def test_odata_count_is_501(monkeypatch):
    env = Env(monkeypatch)
    counted = await env.service.count(env.request("/odata/Sales/$count"))
    status, body = await env.read({"$count": "true"})
    assert counted.status == status == 501
    assert counted.headers["OData-Version"] == "4.0"
    assert json.loads(counted.text)["error"]["code"] == body["error"]["code"] == "unsupported"
    assert not env.queries


async def test_odata_service_document_visibility(monkeypatch):
    finance = definition("finance", odata={**ODATA, "name": "Finance"}, program_slug="finance")
    hidden = definition("hidden", odata={**ODATA, "enabled": False, "name": "Hidden"})
    env = Env(monkeypatch, definition(), finance, hidden)
    assert await env.names() == ["Sales"]
    assert await env.names(programs=("finance",), user_id=2) == ["Finance"]

    response = await env.service.metadata(env.request("/odata/$metadata"))
    assert response.status == 200 and response.content_type == "application/xml"
    assert response.headers["OData-Version"] == "4.0"
    assert b'Name="Sales"' in response.body
    assert b"Finance" not in response.body and b"Hidden" not in response.body
    assert all(probe.close.await_count == 1 for probe in env.probes)
    assert not env.queries


async def test_discovery_omits_a_slug_whose_provider_fails(monkeypatch):
    env = Env(monkeypatch)
    env.probe_failure = RuntimeError("driver secret")
    assert await env.names() == []
    env.probes[0].close.assert_awaited_once()


async def test_odata_explicit_opt_in(monkeypatch):
    env = Env(monkeypatch, definition(odata={key: value for key, value in ODATA.items() if key != "columns"}))
    assert (await env.read())[0] == 200
    prepares = PreparedProvider.prepares
    assert prepares == 1
    for flag in (None, False, 1, "true"):
        env.store.definitions["sales"] = definition(odata={**ODATA, "enabled": flag})
        assert await env.names() == []
        status, body = await env.read()
        assert status == 404 and body["error"]["code"] == "not_found"
    assert PreparedProvider.prepares == prepares


async def test_one_definition_read_and_one_probe_per_page(monkeypatch):
    others = [definition(slug, odata={**ODATA, "name": slug.title()}) for slug in ("returns", "stores")]
    env = Env(monkeypatch, definition(), *others)
    for page in (1, 2):
        assert (await env.read())[0] == 200
        assert (env.store.reads, len(env.probes), len(env.queries)) == (page, page, page)
    assert env.schema_probes == 1


async def test_odata_execution_object_is_authorized(monkeypatch):
    env = Env(monkeypatch)
    allowed = env.service._enforce_source_use

    async def deny_execution(request, query):
        if isinstance(query, FakeQuery):
            raise web.HTTPNotFound()
        return await allowed(request, query)

    env.service._enforce_source_use = deny_execution
    status, body = await env.read()
    assert status == 404 and body["error"]["code"] == "not_found"
    env.queries[0].build_provider.assert_awaited_once()


@pytest.mark.parametrize(("provider", "driver"), [("pg", "pg"), ("warehouse", "bigquery")])
async def test_denied_driver_hides_the_entity_set(monkeypatch, provider, driver):
    """A denial on the real driver of the slug answers 404 and never executes."""
    env = Env(monkeypatch, definition(odata={key: value for key, value in ODATA.items() if key != "columns"}))
    build_probe = env._probe

    def probe(**kwargs: Any) -> SimpleNamespace:
        built = build_probe(**kwargs)
        built.get_source()._definition.provider = provider
        return built

    denied: list[tuple[str, str]] = []

    async def enforce_pbac(request: web.Request, *, resource_type: Any, resource_name: str, action: str) -> None:
        if denied and (action, resource_name) == denied[0]:
            raise web.HTTPNotFound()

    monkeypatch.setattr(odata_module, "QS", probe)
    # Slug visibility is a separate check: allow it, so only the source checks decide.
    monkeypatch.setattr(schema_module, "filter_visible", AsyncMock(return_value=["sales"]))
    del env.service._enforce_sources  # use the real source and driver checks
    env.service._enforce_pbac = enforce_pbac
    env.service._source_driver = AsyncMock(return_value=driver)
    env.app["security"] = object()

    assert (await env.read())[0] == 200  # the schema is now cached for this user
    assert await env.names() == ["Sales"]
    executed = len(env.queries)
    denied.append(("driver:use", driver))

    status, body = await env.read()
    assert status == 404 and body["error"]["code"] == "not_found"
    assert len(env.queries) == executed
    assert await env.names() == []


async def test_prepared_schema_is_cached_per_user(monkeypatch):
    """The second page of one user reuses the schema; another user prepares it again."""
    env = Env(monkeypatch, definition(odata={key: value for key, value in ODATA.items() if key != "columns"}))
    for _ in range(2):
        assert (await env.read(user_id=1))[0] == 200
    assert env.schema_probes == 1
    assert (await env.read(user_id=2))[0] == 200
    assert env.schema_probes == 2


async def test_prepared_schema_isolated_by_credential_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """One user can switch database profiles and return to a cached profile."""
    env = Env(monkeypatch, definition(odata={key: value for key, value in ODATA.items() if key != "columns"}))
    for scope, expected in (("a", 1), ("b", 2), (None, 3), ("a", 3)):
        env.credential_scope = scope
        assert (await env.read(user_id=1))[0] == 200
        assert env.schema_probes == expected


async def test_odata_entity_set_pushdown(monkeypatch):
    env = Env(monkeypatch)
    status, body = await env.read(
        {"$select": "sale_id,amount", "$filter": "owner eq 1", "$orderby": "amount desc", "$top": "2", "$skip": "1"}
    )
    assert status == 200
    assert env.queries[0].conditions == {
        "fields": ["sale_id", "amount"],
        "filter": {"owner": 1},
        "ordering": ["amount DESC", "sale_id"],
        "_limit": 3,
        "_offset": 1,
    }
    assert body["value"] == [{"sale_id": 3, "amount": 1}, {"sale_id": 5, "amount": 1}]
    assert body["@odata.context"] == f"{BASE_URL}/$metadata#Sales(sale_id,amount)"
    assert "@odata.nextLink" not in body
    env.queries[0].close.assert_awaited_once()


async def test_odata_own_order_is_residual_across_pages(monkeypatch):
    stored = definition(query_raw="SELECT * FROM sales ORDER BY sale_id DESC")
    env = Env(monkeypatch, stored)
    env.rows = list(reversed(ROWS))

    pages = await env.pages({"$orderby": "amount desc"})

    assert [row["sale_id"] for page in pages for row in page] == [1, 3, 5, 7, 2, 4, 6]
    assert all(
        not {"ordering", "_limit", "_offset"}.intersection(query.conditions) for query in env.queries
    )


async def test_odata_own_order_detection_matches_real_sql_parser():
    query = "SELECT * FROM sales ORDER BY sale_id DESC"
    runtime = definition(query_raw=query).runtime
    parser = SQLParser(definition=None, conditions=QueryObject(query_raw=query), query=query)
    parser.ordering = ["amount DESC"]

    rendered = await parser.order_by(query)

    assert odata_module._has_own_order(runtime)
    assert odata_module._has_own_order(definition(conditions={"order_by": ["sale_id DESC"]}).runtime)
    assert rendered == "SELECT * FROM sales ORDER BY sale_id DESC, amount DESC"


async def test_odata_stored_ordering_is_replaced_by_request(monkeypatch):
    stored = definition(conditions={"ordering": ["amount DESC"]})
    env = Env(monkeypatch, stored)

    status, _ = await env.read({"$orderby": "sale_id desc"})

    assert status == 200
    assert env.queries[0].conditions["ordering"] == ["sale_id DESC"]


@pytest.mark.parametrize(
    "query_raw",
    [
        "SELECT * FROM (SELECT * FROM sales ORDER BY amount) AS nested",
        "SELECT row_number() OVER (ORDER BY amount) AS rn FROM sales",
        "SELECT 'ORDER BY amount' AS note FROM sales",
    ],
)
async def test_odata_nested_and_string_order_stays_pushable(monkeypatch, query_raw):
    env = Env(monkeypatch)
    stored = definition(query_raw=query_raw)

    capabilities, _ = env.service._pushdown_limits(stored, CAPS)

    assert capabilities == CAPS
    parser = SQLParser(definition=None, conditions=QueryObject(query_raw=query_raw), query=query_raw)
    parser.ordering = ["sale_id"]
    assert await parser.order_by(query_raw) == f"{query_raw} ORDER BY sale_id"


@pytest.mark.parametrize(
    "query_raw",
    [
        "SELECT * FROM sales -- ORDER BY amount\n",
        "SELECT * FROM sales /* ORDER BY amount */",
        'SELECT amount AS "order by" FROM sales',
    ],
)
def test_odata_text_the_parser_takes_for_an_order_is_residual(monkeypatch, query_raw):
    env = Env(monkeypatch)

    capabilities, _ = env.service._pushdown_limits(definition(query_raw=query_raw), CAPS)

    assert not capabilities & odata_module._ORDER_CAPABILITIES


async def test_odata_paging_nextlink(monkeypatch):
    env = Env(monkeypatch)
    pages = await env.pages({})
    assert [len(page) for page in pages] == [3, 3, 1]
    assert [row["sale_id"] for page in pages for row in page] == list(range(1, 8))
    capped = await env.pages({"$top": "5"})
    assert [len(page) for page in capped] == [3, 2]
    exact = await env.pages({"$top": "6"})
    assert [len(page) for page in exact] == [3, 3]
    assert [len(page) for page in await env.pages({"$skip": "4"})] == [3]


@pytest.mark.parametrize("skip", [str(2**63), "9" * 30])
async def test_odata_skip_beyond_int64_is_parse_error_without_query(monkeypatch, skip):
    env = Env(monkeypatch)

    status, body = await env.read({"$skip": skip})

    assert status == 400
    assert body["error"] == {
        "code": "parse",
        "message": "The requested window is out of range.",
        "target": "$skip",
    }
    assert not env.queries


async def test_odata_skip_at_int64_max_is_accepted(monkeypatch):
    env = Env(monkeypatch)

    status, body = await env.read({"$skip": str(2**63 - 1)})

    assert status == 200 and body["value"] == []
    assert len(env.queries) == 1


@pytest.mark.parametrize("caps", [CAPS, NO_SORT])
async def test_odata_ordered_pages(monkeypatch, caps):
    env = Env(monkeypatch)
    env.caps = caps
    env.rows = list(reversed(ROWS))
    pages = await env.pages({"$orderby": "amount desc", "$select": "amount"})
    assert [row for page in pages for row in page] == [{"amount": value} for value in (1, 1, 1, 1, 0, 0, 0)]
    full = await env.pages({"$orderby": "amount desc"})
    assert [row["sale_id"] for page in full for row in page] == [1, 3, 5, 7, 2, 4, 6]

    executed = len(env.queries)
    status, body = await env.read({"$top": "0"})
    assert status == 200 and body["value"] == [] and "@odata.nextLink" not in body
    assert len(env.queries) == executed


async def test_rowid_is_positional_across_pages(monkeypatch):
    attributes = {key: value for key, value in ODATA.items() if key != "key"}
    env = Env(monkeypatch, definition(odata={**attributes, "stable_order": ["sale_id"]}))
    pages = await env.pages({})
    assert [row["__rowid"] for page in pages for row in page] == list(range(7))


@pytest.mark.parametrize("action", ["slug:execute", "datasource:use", "driver:use"])
async def test_odata_pbac_deny_is_404_odata_body(monkeypatch, action):
    env = Env(monkeypatch)
    env.denied = {action}
    status, body = await env.read()
    assert status == 404 and body == {"error": {"code": "not_found", "message": "Entity set not found."}}
    assert not env.queries and env.schema_probes == 0
    assert len(env.probes) == (0 if action == "slug:execute" else 1)
    assert (await env.read(entity="Unknown"))[1] == body


@pytest.mark.parametrize("action", ["datasource:use", "driver:use"])
async def test_odata_resource_denial(monkeypatch, action):
    env = Env(monkeypatch)
    assert await env.names() == ["Sales"]
    probes = env.schema_probes
    env.denied = {action}
    assert await env.names() == []
    response = await env.service.metadata(env.request("/odata/$metadata"))
    assert response.status == 200 and b"EntityType " not in response.body
    assert (await env.read())[0] == 404
    assert env.schema_probes == probes and not env.queries
    assert all(probe.close.await_count == 1 for probe in env.probes)


async def test_odata_direct_visibility(monkeypatch):
    env = Env(monkeypatch)
    assert (await env.read())[0] == 200
    probes, schema_probes = len(env.probes), env.schema_probes
    status, body = await env.read(programs=("finance",), user_id=2)
    assert status == 404 and body["error"]["code"] == "not_found"
    assert (len(env.probes), env.schema_probes, len(env.queries)) == (probes, schema_probes, 1)


async def test_odata_raw_excluded(monkeypatch):
    env = Env(monkeypatch, definition(is_raw=True))
    assert await env.names() == []
    assert (await env.read())[0] == 404
    assert not env.probes and not env.queries and env.schema_probes == 0


async def test_odata_reauthorize_continuation(monkeypatch):
    env = Env(monkeypatch)
    _, body = await env.read()
    link = body["@odata.nextLink"]

    env.denied = {"slug:execute"}
    status, refused = await env.follow(link)
    assert status == 404 and refused["error"]["code"] == "not_found"
    assert len(env.queries) == 1

    env.denied = set()
    env.store.definitions["sales"] = definition(revision="r2")
    status, changed = await env.follow(link)
    assert status == 400 and changed["error"] == {
        "code": "parse",
        "message": "Invalid continuation token.",
        "target": "$skiptoken",
    }
    assert len(env.queries) == 1


async def test_odata_user_filtering(monkeypatch):
    prepared = {key: value for key, value in ODATA.items() if key not in {"columns", "name"}}
    env = Env(monkeypatch, definition(odata={**prepared, "name": "Sales"}))
    env.row_filtering = True

    for user_id, expected in ((1, [1, 2, 3]), (2, [6, 7]), (1, [1, 2, 3]), (2, [6, 7])):
        status, body = await env.read(user_id=user_id)
        assert status == 200
        assert [row["sale_id"] for row in body["value"]] == expected
    assert PreparedProvider.prepares == 2  # one cached schema per caller scope

    status, body = await env.read({"$filter": "owner eq 2", "owner": "2", "user_id": "2"}, user_id=1)
    assert status == 200 and body["value"] == []
    assert env.queries[-1].conditions["filter"] == {"owner": 2}
    assert "user_id" not in env.queries[-1].conditions and "owner" not in env.queries[-1].conditions


@pytest.mark.parametrize(
    ("condition", "pushable"),
    [
        ("created eq 2024-01-15T12:00:00Z", True),
        ("created in (2024-01-15T12:00:00Z, 2024-07-15T12:00:00Z)", False),
        ("created eq 2024-01-15T12:00:00Z or created eq 2024-07-15T12:00:00Z", False),
    ],
)
async def test_odata_local_datetime_filter(
    monkeypatch: pytest.MonkeyPatch, condition: str, pushable: bool
) -> None:
    """Scalar pushdown and in-memory membership agree with serialized local timestamps."""
    columns = [*ODATA["columns"], {"name": "created", "type": "Edm.DateTimeOffset"}]
    env = Env(monkeypatch, definition(odata={**ODATA, "columns": columns, "timezone": "America/New_York"}))
    # Simulate a provider returning timestamp without time zone.
    env.rows = [
        {**ROWS[0], "created": datetime(2024, 1, 15, 7)},  # noqa: DTZ001
        {**ROWS[1], "created": datetime(2024, 1, 15, 12)},  # noqa: DTZ001
    ]
    if pushable:
        await env.read({"$filter": condition})
        assert env.queries[-1].conditions["filter"]["created"] == "2024-01-15T07:00:00-05:00"
        env.caps = CAPS - {"filter"}
    status, body = await env.read({"$filter": condition})
    assert status == 200
    assert "filter" not in env.queries[-1].conditions
    assert [(row["sale_id"], row["created"]) for row in body["value"]] == [(1, "2024-01-15T12:00:00Z")]


async def test_odata_submicrosecond_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep distinct provider instants when the literal has a seventh fractional digit."""
    columns = [*ODATA["columns"], {"name": "created", "type": "Edm.DateTimeOffset", "precision": 7}]
    env = Env(monkeypatch, definition(odata={**ODATA, "columns": columns, "timezone": "America/New_York"}))
    env.caps = CAPS - {"filter"}
    env.rows = [
        {**ROWS[0], "created": pd.Timestamp("2024-01-15T12:00:00.1234567Z")},
        {**ROWS[1], "created": pd.Timestamp("2024-01-15T12:00:00.123456Z")},
    ]
    status, body = await env.read({"$filter": "created eq 2024-01-15T12:00:00.1234567Z"})
    assert status == 200
    assert [row["sale_id"] for row in body["value"]] == [1]


async def test_odata_residual_and_errors(monkeypatch):
    env = Env(monkeypatch)
    options = {"$filter": "owner eq 1", "$orderby": "amount"}
    status, pushed = await env.read(options)
    assert status == 200
    assert [row["sale_id"] for row in pushed["value"]] == [2, 4, 1]
    env.caps = CAPS - {"filter"}
    status, residual = await env.read(options)
    assert status == 200 and residual == pushed
    assert "filter" not in env.queries[-1].conditions and "_limit" not in env.queries[-1].conditions

    monkeypatch.setattr(conf, "QSURL_MAX_RESIDUAL_ROWS", 2)
    status, body = await env.read(options)
    assert status == 400 and body["error"]["code"] == "cost"
    env.queries[-1].close.assert_awaited_once()


@pytest.mark.parametrize(
    "options, status, code",
    [
        ({"$filter": "owner eq"}, 400, "parse"),
        ({"$filter": "missing eq 1"}, 400, "parse"),
        ({"$expand": "x"}, 501, "unsupported"),
        ({"$skiptoken": "nonsense"}, 400, "parse"),
    ],
)
async def test_client_errors(monkeypatch, options, status, code):
    env = Env(monkeypatch)
    result, body = await env.read(options)
    assert (result, body["error"]["code"]) == (status, code)
    assert not env.queries


@pytest.mark.parametrize("returned", [False, True])
async def test_provider_failure_is_sanitized(monkeypatch, returned):
    env = Env(monkeypatch)
    if returned:
        env.returned_error = "relation secret_table does not exist"
    else:
        env.failure = RuntimeError("relation secret_table does not exist")
    request = env.request()
    response = await env.service.entity_set(request)
    assert response.status == 500
    assert json.loads(response.text) == {"error": {"code": "execution", "message": "The query could not be executed."}}
    assert request["qs_execution_error"] is True
    assert request["qs_odata_slug"] == "sales"
    env.queries[0].close.assert_awaited_once()


async def test_probe_failure_is_sanitized_and_closed(monkeypatch):
    env = Env(monkeypatch)
    env.probe_failure = RuntimeError("password=secret")
    status, body = await env.read()
    assert status == 500 and body["error"]["code"] == "execution" and "secret" not in json.dumps(body)
    env.probes[0].close.assert_awaited_once()


@pytest.mark.parametrize("source", ["probe", "build_provider", "query"])
@pytest.mark.parametrize("denial", ["query", "user_filter"])
async def test_access_denials_are_mapped_without_execution_error(monkeypatch, source, denial):
    """Map access failures from every query stage without exposing their details."""
    env = Env(monkeypatch)
    message = "private denial detail"
    if denial == "query":
        error = QueryAccessDenied(message)
        expected_status, expected_code = 404, "not_found"
    else:
        error = UserFilterDenied(message, reason_code="private_rule", slug="sales")
        expected_status, expected_code = 403, "forbidden"

    if source == "probe":
        env.probe_failure = error
    elif source == "build_provider":
        env.build_provider_failure = error
    else:
        env.failure = error

    request = env.request()
    response = await env.service.entity_set(request)
    body = json.loads(response.text)
    assert response.status == expected_status
    assert body["error"]["code"] == expected_code
    assert message not in response.text and "private_rule" not in response.text
    assert "qs_execution_error" not in request

    if source == "probe":
        env.probes[0].close.assert_awaited_once()
    else:
        env.queries[0].close.assert_awaited_once()

    if denial == "query":
        unknown = await env.service.entity_set(env.request(entity="Unknown"))
        assert json.loads(unknown.text) == body


async def test_tenant_store_unavailable_is_503_without_execution_error(monkeypatch):
    """Map a definition-store outage to a generic, retryable OData response."""
    env = Env(monkeypatch)
    request = env.request()
    response = env.service._fail(
        request, TenantError("database password=secret", error_code="tenant_store_unavailable")
    )
    assert response.status == 503
    assert json.loads(response.text) == {
        "error": {"code": "unavailable", "message": "Service Unavailable"}
    }
    assert "secret" not in response.text and "qs_execution_error" not in request


@pytest.mark.parametrize("failing_read", ["definitions", "program_filter"])
@pytest.mark.parametrize("endpoint", ["service_document", "metadata", "entity_set"])
async def test_store_outage_during_a_request_is_503(monkeypatch, endpoint, failing_read):
    """A store that goes down after startup answers 503 through the real repository."""
    env = Env(monkeypatch)

    async def connection_factory():
        raise UninitializedError("database password=secret")

    repository = DefinitionRepository(registry=env.store, connection_factory=connection_factory)
    if failing_read == "program_filter":
        repository.odata_enabled = env.store.odata_enabled  # definitions load, the next read fails
    env.app["qs_connection"].get_definition_repository = AsyncMock(return_value=repository)
    paths = {
        "service_document": "/odata",
        "metadata": "/odata/$metadata",
        "entity_set": "/odata/Sales",
    }
    request = env.request(paths[endpoint])
    response = await getattr(env.service, endpoint)(request)

    assert response.status == 503
    assert json.loads(response.text) == {"error": {"code": "unavailable", "message": "Service Unavailable"}}
    assert "secret" not in response.text
    assert "qs_execution_error" not in request


@pytest.mark.parametrize("empty", ["raised", "returned", "rows"])
async def test_empty_result_is_200(monkeypatch, empty):
    env = Env(monkeypatch)
    if empty == "raised":
        env.failure = DataNotFound("none")
    elif empty == "returned":
        env.returned_error = DataNotFound("none")
    else:
        env.rows = []
    status, body = await env.read()
    assert status == 200 and body["value"] == [] and "@odata.nextLink" not in body
    env.queries[0].close.assert_awaited_once()


def _bare_request(env: Env, headers: dict, mechanism: str, userdata: dict | None = None) -> web.Request:
    """Return a request whose session has not been loaded."""
    request = make_mocked_request("GET", "/odata", app=env.app, headers=headers)
    request[AUTH_MECHANISM_KEY] = mechanism
    if userdata is not None:
        request["userdata"] = userdata
    return request


@pytest.mark.parametrize(
    "headers, mechanism, userdata, status",
    [
        ({}, AUTH_MECHANISM_COOKIE, None, 200),
        ({"Authorization": "Bearer t"}, AUTH_MECHANISM_BEARER, {"user_id": 1}, 200),
        ({"Authorization": "Bearer t"}, AUTH_MECHANISM_BEARER, {AUTH_SESSION_OBJECT: {"user_id": 1}}, 200),
        ({"Authorization": "Bearer t"}, AUTH_MECHANISM_BEARER, {"user_id": 2}, 401),
        ({"Authorization": "Bearer t"}, AUTH_MECHANISM_BEARER, None, 401),
    ],
)
async def test_session_loading_and_bearer_owner(monkeypatch, headers, mechanism, userdata, status):
    env = Env(monkeypatch)
    session = {AUTH_SESSION_OBJECT: {"user_id": 1, "programs": ["sales"]}}
    getter = AsyncMock(return_value=session)
    monkeypatch.setattr("querysource.handlers.abstract.get_session", getter)
    request = _bare_request(env, headers, mechanism, userdata)
    if status == 401:
        with pytest.raises(web.HTTPUnauthorized):
            await env.service.service_document(request)
        assert not env.probes
    else:
        assert (await env.service.service_document(request)).status == 200
    getter.assert_awaited_once()


async def test_apikey_caller_never_loads_a_session(monkeypatch):
    env = Env(monkeypatch)
    env.app.update(security=MagicMock(), policy_evaluator=MagicMock())
    env.service.resolver.visible = AsyncMock(return_value=[])
    getter = AsyncMock()
    monkeypatch.setattr("querysource.handlers.abstract.get_session", getter)
    claims = {"user_id": 9, "programs": ["sales"]}
    request = _bare_request(env, {"X-API-KEY": "k"}, AUTH_MECHANISM_APIKEY, {AUTH_SESSION_OBJECT: claims})
    request["authenticated"] = True
    assert (await env.service.service_document(request)).status == 200
    getter.assert_not_awaited()
    assert request["user_session"]["user_id"] == 9


@pytest.mark.parametrize(
    "fields",
    [
        {"filtering": {"owner": 1}},
        {"user_filtering": True},
        {"conditions": {"owner": 1}},
        {"query_raw": "SELECT * FROM sales WHERE owner = {owner}"},
    ],
)
async def test_odata_filter_stays_in_memory_for_definition_filters(monkeypatch, fields):
    env = Env(monkeypatch, definition(**fields))
    status, body = await env.read({"$filter": "owner eq 1"})
    assert status == 200, body
    assert body["value"]
    assert "filter" not in env.queries[-1].conditions
