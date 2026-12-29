"""Stored MultiQuery authorisation through the production routes and the real PBAC evaluator."""
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth import conf

import querysource.queries.multi as multiqs_module
from querysource.handlers import multi as handler_module
from querysource.queries.multi import MultiQS
from querysource.services import QuerySource
from querysource.tenants import TenantRegistry

_POLICY = """
version: "1.0"
defaults:
  effect: deny
policies:
  - name: readers
    effect: allow
    resources: ["slug:report", "slug:child_ok", "slug:file_ok"]
    actions: ["slug:execute"]
    subjects:
      groups: ["readers", "writers", "raw"]
    priority: 10
  - name: writers
    effect: allow
    resources: ["datasource:pg_admin", "datasource:db", "driver:db"]
    actions: ["datasource:use", "driver:use"]
    subjects:
      groups: ["writers"]
    priority: 10
  - name: readers_sources
    effect: allow
    resources: ["datasource:db", "driver:db"]
    actions: ["datasource:use", "driver:use"]
    subjects:
      groups: ["readers"]
    priority: 10
  - name: raw
    effect: allow
    resources: ["raw_query:raw_query", "driver:pg"]
    actions: ["raw_query:execute", "driver:use"]
    subjects:
      groups: ["raw"]
    priority: 10
"""
_OK = {"a": {"slug": "child_ok"}}
_RAW = {"r": {"query": "SELECT 1", "driver": "pg"}}


@pytest_asyncio.fixture
async def v3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    """Serve the real routes; record which sources would start instead of running them."""
    (tmp_path / "policy.yaml").write_text(_POLICY)
    monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", True)

    @web.middleware
    async def authenticated(request: web.Request, handler):
        """Stand in for the navigator-auth middleware: the guardian requires its mark."""
        request["authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[authenticated])
    QuerySource(lazy=True).setup(app)
    app.on_startup.clear()
    app.on_shutdown.clear()
    app["qs_tenant_registry"] = TenantRegistry()

    claims = {"user_id": 7, "username": "reader", "groups": ["readers"], "roles": []}
    session = {conf.AUTH_SESSION_OBJECT: claims}
    get_session = AsyncMock(return_value=session)
    monkeypatch.setattr("querysource.handlers.abstract.get_session", get_session)
    monkeypatch.setattr("navigator_auth.abac.guardian.get_session", get_session)

    started: list = []

    def _source(name, *args, **kwargs):
        started.append(name)
        raise RuntimeError("stop after dispatch")

    monkeypatch.setattr(multiqs_module, "ThreadQuery", _source)
    monkeypatch.setattr(multiqs_module, "FileSource", _source)
    loaded = SimpleNamespace(identity=None, runtime=SimpleNamespace(provider="db"), revision="r")
    repo = SimpleNamespace(
        registry=SimpleNamespace(resolve=lambda tenant: None), get=AsyncMock(return_value=loaded)
    )
    monkeypatch.setattr(MultiQS, "get_definition_repository", AsyncMock(return_value=repo))
    get_slug = AsyncMock()
    monkeypatch.setattr(MultiQS, "get_slug", get_slug)

    async with TestClient(TestServer(app)) as client:

        async def run(pipeline: dict | None = None, *, slug: str = "report", body: dict | None = None) -> int:
            raw = "SELECT 1" if pipeline is None else json.dumps(pipeline)
            get_slug.return_value = SimpleNamespace(query_raw=raw)
            path = f"/api/v3/queries/{slug}" if slug else "/api/v3/queries"
            return (await client.post(path, json=body or {})).status

        yield SimpleNamespace(run=run, started=started, claims=claims, get_slug=get_slug, app=app)


async def test_denied_parent_is_not_even_loaded(v3: SimpleNamespace) -> None:
    """A slug without a grant answers 404 before its definition is read."""
    assert await v3.run(slug="secret") == 404
    v3.get_slug.assert_not_awaited()
    assert v3.started == []


async def test_no_session_is_denied(v3: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """PBAC on and no session: fail closed."""
    monkeypatch.setattr("querysource.handlers.abstract.get_session", AsyncMock(return_value=None))
    assert await v3.run() == 404
    assert v3.started == []


@pytest.mark.parametrize(
    "pipeline",
    [
        {"queries": {**_OK, "b": {"slug": "secret"}}},
        {"queries": {"child_ok": {"slug": "secret"}}},
        {"queries": _OK, "files": {"secret_file": {"path": "/x.csv"}}},
        {"queries": {**_OK, **_RAW}},
        {"queries": _OK, "Output": [{"TableDelete": {}}]},
        {"queries": _OK, "Output": [{"ExecuteSQL": {}}]},
        {"queries": {"a": {"slug": "child_ok", "pre-hook": "UPDATE t SET a = 1"}}},
    ],
    ids=["child", "child_behind_allowed_alias", "file", "raw", "table_delete", "execute_sql", "hook"],
)
async def test_one_denied_component_runs_nothing(v3: SimpleNamespace, pipeline: dict) -> None:
    """An allowed parent does not authorise what its stored definition contains."""
    assert await v3.run(pipeline) == 404
    assert v3.started == []


@pytest.mark.parametrize(
    "group,pipeline,first",
    [
        ("readers", None, "report"),
        ("readers", {"queries": _OK}, "a"),
        ("readers", {"files": {"file_ok": {"path": "/x.csv"}}}, "file_ok"),
        ("raw", {"queries": _RAW}, "r"),
        ("writers", {"queries": _OK, "Output": [{"TableDelete": {}}]}, "a"),
    ],
    ids=["plain_slug", "child", "file", "raw", "write"],
)
async def test_granted_pipeline_is_dispatched(
    v3: SimpleNamespace, group: str, pipeline: dict | None, first: str
) -> None:
    """With every grant the run starts as before."""
    v3.claims["groups"] = [group]
    assert await v3.run(pipeline) != 404
    assert v3.started == [first]


async def test_inline_raw_child_requires_raw_query(v3: SimpleNamespace) -> None:
    """issue:9c790042315d — inline SQL inside ``queries`` needs raw_query:execute."""
    body = {"queries": {"child_ok": {"query": "SELECT 1", "driver": "pg"}}}
    assert await v3.run(slug="", body=body) == 404
    assert v3.started == []

    v3.claims["groups"] = ["raw"]
    assert await v3.run(slug="", body=body) != 404
    assert v3.started == ["child_ok"]


async def test_pbac_disabled_checks_nothing(v3: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a guardian the preflight stays a no-op."""
    enforce = AsyncMock()
    monkeypatch.setattr(handler_module.QueryHandler, "_enforce_pbac", enforce)
    handler = handler_module.QueryHandler.__new__(handler_module.QueryHandler)
    handler.logger = MagicMock()
    request = MagicMock(spec=web.Request)
    request.app = {}
    await handler._authorize_pipeline(request, {"b": {"slug": "secret"}, **_RAW}, {"f": {}}, [], {})
    enforce.assert_not_awaited()


async def test_multiqs_without_authorizer_is_unchanged(v3: SimpleNamespace) -> None:
    """The scheduler builds MultiQS(slug=...) with no request; nothing extra is checked."""
    v3.get_slug.return_value = SimpleNamespace(query_raw=json.dumps({"queries": {"b": {"slug": "secret"}}}))
    with pytest.raises(Exception):
        await MultiQS(slug="anything").query()
    assert v3.started == ["b"]
