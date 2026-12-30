"""TrocToken boundaries on the service slug route, with the real middleware and PBAC evaluator."""

from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth import conf
from navigator_auth.backends.troc import TrocToken
from navigator_auth.exceptions import InvalidAuth

from querysource.handlers.service import QueryService
from querysource.services import QuerySource
from querysource.tenants import TenantRegistry

_PATH = "/api/v1/service/queries/report"
_HEADERS = {"Authorization": "TrocToken opaque"}
_POLICY = """
version: "1.0"
defaults:
  effect: deny
policies:
  - name: reports
    effect: allow
    resources: ["slug:report", "driver:db", "datasource:db"]
    actions: ["slug:execute", "driver:use", "datasource:use"]
    subjects:
      groups: ["readers"]
      auth_methods: ["partner"]
    priority: 10
"""


@pytest_asyncio.fixture
async def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    """Use production routes; only the token codec, the user store and the data source are replaced."""
    (tmp_path / "policy.yaml").write_text(_POLICY)
    monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", True)
    app = web.Application()
    QuerySource(lazy=True).setup(app)
    app.on_startup.clear()
    app.on_shutdown.clear()
    app["qs_tenant_registry"] = TenantRegistry()
    definition = SimpleNamespace(runtime=SimpleNamespace(provider="db"))
    app["qs_definition_repository"] = SimpleNamespace(get=AsyncMock(return_value=definition))
    monkeypatch.setattr(app["abac"]._auditlog, "log", AsyncMock())
    backend = TrocToken(user_model=MagicMock())
    claims = {"user_id": 7, "id": 7, "username": "reader", "email": "reader@example.com", "groups": ["readers"]}
    user = {backend.userid_attribute: 7, "email": "reader@example.com"}
    backend.verify_exceptions = AsyncMock(return_value=False)
    backend.get_token = AsyncMock(return_value=({"sub": "7"}, 7))
    backend.check_credentials = AsyncMock(return_value=(user, {conf.AUTH_SESSION_OBJECT: claims}))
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
            client=client, backend=backend, claims=claims, cookie=cookie, source=source, definition=definition,
        )


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_token_uses_its_user_and_no_session(service: SimpleNamespace, method: str) -> None:
    """The stored user of the token reaches the policies and the provider; a session is never read."""
    response = await service.client.request(method, _PATH, headers=_HEADERS)
    assert response.status == 200
    service.cookie.assert_not_awaited()
    session = service.source.await_args.args[0]["user_session"]
    assert session["user_id"] == 7 and session["username"] == "reader"
    assert session[conf.AUTH_SESSION_OBJECT]["groups"] == ["readers"]


async def test_token_in_the_query_string(service: SimpleNamespace) -> None:
    """``?auth=`` makes the backend hand over a sanitized copy of the request."""
    assert (await service.client.get(_PATH + "?auth=opaque")).status == 200


async def test_policies_decide(service: SimpleNamespace) -> None:
    """A valid token grants neither other slugs nor the slug to other groups."""
    assert (await service.client.get(_PATH + "2", headers=_HEADERS)).status == 404
    service.claims["groups"] = ["others"]
    assert (await service.client.get(_PATH, headers=_HEADERS)).status == 404
    service.source.assert_not_awaited()


async def test_token_runs_no_stored_multi(service: SimpleNamespace) -> None:
    """A stored pipeline can write: it stays closed, unlike for API keys with explicit grants."""
    service.definition.runtime.provider = "multi"
    assert (await service.client.get(_PATH, headers=_HEADERS)).status == 403
    service.source.assert_not_awaited()


async def test_invalid_token_or_missing_identity(service: SimpleNamespace) -> None:
    """Fail closed without a user id, with a second credential and with a rejected token."""
    assert (await service.client.get(_PATH, headers={**_HEADERS, "X-API-KEY": "k"})).status == 401
    service.claims["user_id"] = None
    assert (await service.client.get(_PATH, headers=_HEADERS)).status == 401
    service.backend.get_token.side_effect = InvalidAuth("invalid")
    assert (await service.client.get(_PATH, headers=_HEADERS)).status == 401
    service.source.assert_not_awaited()


async def test_other_routes_stay_closed(service: SimpleNamespace) -> None:
    """The request-local identity exists on the service route only."""
    for path in ("/api/v2/services/queries/report", "/api/v1/queries/acme/report"):
        assert (await service.client.get(path, headers=_HEADERS)).status in (400, 404), path
    service.source.assert_not_awaited()
