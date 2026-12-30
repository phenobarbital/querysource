"""API-key boundaries with the real navigator-auth middleware and PBAC evaluator."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth import conf
from navigator_auth.backends import APIKeyAuth
from navigator_auth.exceptions import InvalidAuth

from querysource import services
from querysource.handlers.service import QueryService
from querysource.services import QuerySource
from querysource.tenants import QueryIdentity, TenantRegistry

_PATH = "/api/v1/service/queries/report"
_POLICY = """
version: "1.0"
defaults:
  effect: deny
policies:
  - name: reports
    effect: allow
    resources: ["slug:report", "driver:db", "datasource:db", "datasource:http"]
    actions: ["slug:execute", "driver:use", "datasource:use"]
    subjects:
      groups: ["readers"]
    priority: 10
"""


@pytest_asyncio.fixture
async def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    """Use production routes with in-memory replacements for external data sources."""
    (tmp_path / "policy.yaml").write_text(_POLICY)
    monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", True)
    monkeypatch.setattr(services, "TemplateParser", MagicMock())
    app = web.Application()
    QuerySource(lazy=True).setup(app)
    app.on_startup.clear()
    app.on_shutdown.clear()
    app["qs_tenant_registry"] = TenantRegistry()
    definition = SimpleNamespace(runtime=SimpleNamespace(provider="db"))
    repo = SimpleNamespace(get=AsyncMock(return_value=definition))
    app["qs_definition_repository"] = repo
    audit = AsyncMock()
    monkeypatch.setattr(app["abac"]._auditlog, "log", audit)
    backend = APIKeyAuth(user_model=MagicMock())
    claims = {"user_id": 7, "username": "reader", "groups": ["readers"], "roles": []}
    backend.authorize = AsyncMock(return_value={conf.AUTH_SESSION_OBJECT: claims, backend.session_key_property: "id"})
    backend.verify_exceptions = AsyncMock(return_value=False)
    backend.create_user = AsyncMock(return_value=SimpleNamespace())
    backend._record_usage = AsyncMock()
    app.middlewares.append(backend.auth_middleware)
    cookie = AsyncMock(return_value=None)
    monkeypatch.setattr("querysource.handlers.abstract.get_session", cookie)
    query = SimpleNamespace(
        accepts=lambda: None,
        build_provider=AsyncMock(),
        _qs=SimpleNamespace(_definition=SimpleNamespace(provider="db")),
    )
    source = AsyncMock(return_value=query)
    monkeypatch.setattr(QueryService, "get_source", source)
    output = MagicMock()
    output.return_value.response = AsyncMock(return_value=web.Response(status=200))
    monkeypatch.setattr("querysource.handlers.service.DataOutput", output)
    async with TestClient(TestServer(app)) as client:
        yield SimpleNamespace(
            client=client, backend=backend, claims=claims, cookie=cookie, source=source,
            definition=definition, repo=repo, query=query, output=output, audit=audit,
            headers={"X-API-KEY": token_urlsafe()},
        )


@pytest.mark.integration
def test_settings_do_not_reintroduce_troctoken_v1() -> None:
    """Consumer settings must not re-enable the removed cipher.

    The navconfig conf object may carry CYPHER_TYPE from a local operator
    settings file (settings/settings.py).  The guard is that neither the
    querysource package nor its conf module defines or references it.
    """
    import querysource.conf as _mod  # noqa: PLC0415

    source = Path(_mod.__file__).read_text(encoding="utf-8")
    assert "CYPHER_TYPE" not in source, "querysource/conf.py must not reference CYPHER_TYPE"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_key_uses_owner_and_no_session(service: SimpleNamespace, method: str) -> None:
    """A verified key's claims reach all PBAC checks and the provider."""
    response = await service.client.request(method, _PATH, headers=service.headers)
    assert response.status == 200
    service.cookie.assert_not_awaited()
    service.backend.authorize.assert_awaited_once()
    service.repo.get.assert_awaited_once()
    request = service.source.await_args.args[0]
    assert request["user_session"][conf.AUTH_SESSION_OBJECT] == service.claims
    assert request["user_session"]["username"] == "reader"
    assert request["user_session"]["userinfo"] == service.claims
    assert service.source.await_args.kwargs["definition"] is service.definition
    assert service.source.await_args.kwargs["tenant"] is None
    service.audit.assert_awaited_once()
    record, status, actor = service.audit.await_args.args
    assert status == "SUCCESS" and actor.id == "7"
    assert "querysource.slug=report" in record.response


@pytest.mark.asyncio
async def test_key_restrictions(service: SimpleNamespace) -> None:
    """Only GET and POST of stored service and v3 slugs opt in to API keys."""
    routes = service.client.server.app.router.routes()
    assert {(r.method, r.resource.canonical) for r in routes if getattr(r.handler, "__allow_apikeys__", False)} == {
        (method, path)
        for path in ("/api/v1/service/queries/{slug}", "/api/v3/queries/{slug}{meta}")
        for method in ("GET", "POST")
    }
    for path in (
        "/api/v1/queries/run", "/api/v3/queries", "/api/v3/queries/report?apikey=x", "/api/v1/acme/queries/report",
        "/api/v1/queries/acme/report", "/api/v2/services/queries/report", "/api/v2/test/queries", _PATH + "?apikey=x",
    ):
        response = await service.client.post(path, headers=service.headers)
        assert response.status == 403, path
    service.backend.authorize.assert_not_awaited()
    service.repo.get.assert_not_awaited()
    service.source.assert_not_awaited()


@pytest.mark.asyncio
async def test_v3_requires_verified_key_and_multi_provider(service: SimpleNamespace) -> None:
    """Reject unverified headers before lookup and never dispatch a single query via v3."""
    path = "/api/v3/queries/report"
    service.backend.verify_exceptions.return_value = True
    assert (await service.client.get(path, headers=service.headers)).status == 401
    service.repo.get.assert_not_awaited()
    service.backend.verify_exceptions.return_value = False
    assert (await service.client.get(path, headers=service.headers)).status == 404
    service.repo.get.assert_awaited_once()
    service.cookie.assert_not_awaited()
    service.source.assert_not_awaited()


@pytest.mark.asyncio
async def test_key_without_grant_cannot_run_stored_multi(
    service: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored pipeline stays closed to a key that no grant names."""
    # A host with the session system installed, where a key still has no session.
    monkeypatch.setattr("navigator_auth.abac.guardian.get_session", AsyncMock(return_value=None))
    service.definition.identity = QueryIdentity(
        store=service.client.server.app["qs_tenant_registry"].resolve(None), slug="report"
    )
    service.definition.revision = "r"
    service.definition.runtime.provider = "multi"
    service.definition.runtime.query_raw = json.dumps({"queries": {"child": {"slug": "report"}}})
    # This fixture loads no apikeys.yaml: a missing default deny refuses the key.
    assert (await service.client.get(_PATH, headers=service.headers)).status == 403
    service.source.assert_not_awaited()
    assert service.audit.await_args.args[1] == "ERROR"


@pytest.mark.asyncio
async def test_key_enforces_policy_before_lookup_and_output(service: SimpleNamespace) -> None:
    """Neither a valid key nor a valid slug implies a driver grant."""
    assert (await service.client.get(_PATH + "2", headers=service.headers)).status == 404
    service.repo.get.assert_not_awaited()
    # datasource:http is granted and driver:http is not.
    service.query._qs._definition.provider = "http"
    assert (await service.client.get(_PATH, headers=service.headers)).status == 404
    service.output.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_key_or_missing_identity(service: SimpleNamespace) -> None:
    """Never use a cookie to repair an invalid or unverified API-key request."""
    service.claims.clear()
    assert (await service.client.get(_PATH, headers=service.headers)).status == 401
    service.backend.authorize.side_effect = InvalidAuth("invalid", status=401)
    assert (await service.client.get(_PATH, headers=service.headers)).status == 401
    service.backend.verify_exceptions.return_value = True
    assert (await service.client.get(_PATH, headers=service.headers)).status == 401
    service.cookie.assert_not_awaited()
    service.repo.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_cookie_and_anonymous_access(service: SimpleNamespace) -> None:
    """Without a key, ordinary session-based policy checks remain in force."""
    assert (await service.client.get(_PATH)).status == 404
    service.cookie.return_value = {conf.AUTH_SESSION_OBJECT: service.claims}
    assert (await service.client.get(_PATH)).status == 200
    service.backend.authorize.assert_not_awaited()


@pytest.mark.asyncio
async def test_key_requires_pbac(service: SimpleNamespace) -> None:
    """A missing policy evaluator cannot authorize a key even in a permissive host."""
    service.client.server.app.pop("policy_evaluator")
    assert (await service.client.get(_PATH, headers=service.headers)).status == 403
    service.repo.get.assert_not_awaited()
