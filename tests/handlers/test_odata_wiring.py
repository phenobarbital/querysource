"""OData routes with production query auditing and navigator-auth middleware."""

import asyncio
import json
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth import AuthHandler
from navigator_auth.backends import APIKeyAuth
from navigator_auth.conf import AUTH_MECHANISM_BEARER, AUTH_MECHANISM_COOKIE, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_session import SessionData
from navigator_session.middleware import session_middleware
from navigator_session.storages.abstract import AbstractStorage

from querysource import conf, services
from querysource.odata.errors import ODataError
from querysource.odata.schema import EdmProperty, EntitySchema, SchemaAccess

_PATH = "/odata/Sales"
_AUTHORIZATION_URI = "https://login.example.test/authorize"
_POLICY = """
version: "1.0"
defaults:
  effect: deny
policies:
  - name: sales
    effect: allow
    resources: ["slug:monthly_sales"]
    actions: ["slug:execute"]
    subjects:
      groups: ["readers"]
    priority: 10
"""


@pytest.fixture
def odata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Use production routes with in-memory credential, session and data sources."""
    (tmp_path / "policy.yaml").write_text(_POLICY)
    monkeypatch.setattr(services, "QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr(services, "QS_PBAC_ENABLED", True)
    monkeypatch.setattr(services, "ODATA_ENABLED", True)
    monkeypatch.setattr(conf, "ODATA_ENABLED", True)
    monkeypatch.setattr(conf, "ODATA_BASE_URL", "https://query.example.test/odata")
    monkeypatch.setattr(conf, "ODATA_RESOURCE_URI", None)
    monkeypatch.setattr(conf, "ODATA_AUTHORIZATION_URI", _AUTHORIZATION_URI)
    monkeypatch.setattr(services, "TemplateParser", MagicMock())

    app = web.Application()
    services.QuerySource(lazy=True).setup(app)
    app.on_startup.clear()
    app.on_shutdown.clear()

    audit = app["abac"]._auditlog
    sink = MagicMock()
    monkeypatch.setattr(audit, "_otel", sink)
    monkeypatch.setattr(audit, "_family", "otel")

    claims = {"user_id": 7, "username": "reader", "groups": ["readers"], "roles": []}
    auth = AuthHandler(backends=(), authz_backends=(), enable_authdb=False)
    backend = APIKeyAuth(user_model=MagicMock(), identity=auth._idp)
    backend.authorize = AsyncMock(return_value={AUTH_SESSION_OBJECT: claims, backend.session_key_property: "id"})
    backend.verify_exceptions = AsyncMock(return_value=False)
    backend.create_user = AsyncMock(return_value=SimpleNamespace())
    backend._record_usage = AsyncMock()
    token_claims = dict(claims)
    decode = MagicMock(side_effect=lambda code: (None, dict(token_claims) if code else None))
    monkeypatch.setattr(auth._idp, "decode_token", decode)
    session = SessionData(data={AUTH_SESSION_OBJECT: claims})
    session["user"] = session.encode(SimpleNamespace(user_id=claims["user_id"]))
    storage = MagicMock(spec=AbstractStorage)
    storage.load_session = AsyncMock(return_value=session)
    app.middlewares.extend([session_middleware(app, storage), backend.auth_middleware, auth.auth_middleware])

    handler = next(
        route.handler.__self__ for route in app.router.routes() if route.resource.canonical == "/odata/{entity_set}"
    )
    schema = EntitySchema(
        entity_set="Sales",
        slug="monthly_sales",
        properties=(EdmProperty(name="id", column="id", edm_type="Edm.Int64", nullable=False),),
        key=("id",),
        stable_order=("id",),
        revision="r1",
        source="declared",
    )
    definition = SimpleNamespace(identity=SimpleNamespace(slug=schema.slug))
    monkeypatch.setattr(handler.resolver, "visible", AsyncMock(return_value=[schema]))
    monkeypatch.setattr(handler.resolver, "resolve_definition", AsyncMock(return_value=definition))
    monkeypatch.setattr(handler.resolver, "get", AsyncMock(return_value=schema))
    monkeypatch.setattr(handler, "_provider_access", AsyncMock(return_value=SchemaAccess(True)))
    monkeypatch.setattr(handler, "_enforce_source_pbac", AsyncMock(return_value=("warehouse", "pg")))
    monkeypatch.setattr(handler, "resolve_capabilities", AsyncMock(return_value=(frozenset(), True)))
    query = SimpleNamespace(build_provider=AsyncMock(), query=AsyncMock(return_value=([{"id": 1}], None)), close=AsyncMock())
    source = AsyncMock(return_value=query)
    monkeypatch.setattr(handler, "get_source", source)

    app.freeze()
    return SimpleNamespace(
        app=app,
        backend=backend,
        decode=decode,
        storage=storage,
        token_claims=token_claims,
        claims=claims,
        query=query,
        source=source,
        resolver=handler.resolver,
        sink=sink,
        headers={"X-API-KEY": token_urlsafe()},
    )


async def _get(
    app: web.Application,
    path: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
) -> web.Response:
    """Dispatch an HTTP GET through aiohttp's router and assembled middleware chain."""
    if params:
        path += "?" + urlencode(params)
    request = make_mocked_request("GET", path, headers=headers, app=app)
    return await app._handle(request)


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer"}])
async def test_odata_challenge_runs_before_auth(odata: SimpleNamespace, headers: dict[str, str]) -> None:
    """Anonymous discovery and empty bearer probes are handled before authentication."""
    response = await _get(odata.app, "/odata/", headers)
    assert response.status == 401
    assert response.headers["WWW-Authenticate"] == f'Bearer authorization_uri="{_AUTHORIZATION_URI}"'
    assert response.headers["OData-Version"] == "4.0"
    odata.backend.verify_exceptions.assert_not_awaited()
    odata.decode.assert_not_called()
    odata.sink.offer.assert_not_called()


@pytest.mark.asyncio
async def test_odata_apikey_header_real_middleware(odata: SimpleNamespace) -> None:
    """Only the opted-in OData reads accept a verified header key."""
    for path in ("/odata/", "/odata/$metadata", _PATH):
        response = await _get(odata.app, path, odata.headers)
        assert response.status == 200, response.text
    assert json.loads(response.text)["value"] == [{"id": 1}]
    assert odata.backend.authorize.await_count == 3
    assert odata.source.await_args.args[0]["user_session"][AUTH_SESSION_OBJECT] == odata.claims
    odata.storage.load_session.assert_not_awaited()
    odata.sink.offer.assert_called_once()

    for path in ("/odata/", "/odata/$metadata", _PATH):
        response = await _get(odata.app, path, odata.headers, {"apikey": "private"})
        assert response.status == 403
    assert (await _get(odata.app, _PATH + "/$count", odata.headers)).status == 403
    assert odata.backend.authorize.await_count == 3
    assert odata.sink.offer.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "mechanism"),
    [
        ({"Authorization": "Bearer navigator-token"}, AUTH_MECHANISM_BEARER),
        ({"Cookie": "session=test"}, AUTH_MECHANISM_COOKIE),
    ],
)
async def test_odata_navigator_session(
    odata: SimpleNamespace,
    headers: dict[str, str],
    mechanism: str,
) -> None:
    """Navigator's middleware binds the actual bearer or cookie caller."""
    response = await _get(odata.app, _PATH, headers)
    assert response.status == 200, response.text
    request = odata.source.await_args.args[0]
    assert request[AUTH_MECHANISM_KEY] == mechanism
    assert request["user_session"][AUTH_SESSION_OBJECT] == odata.claims
    odata.storage.load_session.assert_awaited_once()
    if mechanism == AUTH_MECHANISM_BEARER:
        assert request["userdata"] == odata.token_claims
        odata.token_claims["user_id"] = 8
        response = await _get(odata.app, _PATH, headers)
        assert response.status == 401
        assert response.headers["WWW-Authenticate"] == f'Bearer authorization_uri="{_AUTHORIZATION_URI}"'
        odata.source.assert_awaited_once()
    else:
        assert odata.storage.load_session.await_args.kwargs["ignore_cookie"] is False
        odata.sink.offer.reset_mock()
        assert (await _get(odata.app, _PATH + "/$count", headers)).status == 501
        odata.sink.offer.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outcome", "status", "slug"),
    [
        ("success", 200, "monthly_sales"),
        ("unauthorized", 401, "-"),
        ("forbidden", 403, "-"),
        ("unknown", 404, "-"),
        ("parse", 400, "monthly_sales"),
        ("execution", 500, "monthly_sales"),
        ("cancelled", 499, "monthly_sales"),
    ],
)
async def test_odata_usage_outcomes(odata: SimpleNamespace, outcome: str, status: int, slug: str) -> None:
    """Audit each terminal entity outcome once, including cancellations and early refusals."""
    params = {}
    headers = odata.headers
    if outcome == "unauthorized":
        headers = {}
    elif outcome == "forbidden":
        params["apikey"] = "private-url-key"
    elif outcome == "unknown":
        odata.resolver.resolve_definition.side_effect = ODataError("not_found", "Entity set not found.")
    elif outcome == "parse":
        params["$filter"] = "missing eq 'private-filter'"
    elif outcome == "execution":
        odata.query.query.side_effect = RuntimeError("private-provider-error")

    if outcome == "cancelled":
        odata.query.query.side_effect = asyncio.CancelledError
        with pytest.raises(asyncio.CancelledError):
            await _get(odata.app, _PATH, headers)
        odata.query.close.assert_awaited_once()
    else:
        response = await _get(odata.app, _PATH, headers, params)
        assert response.status == status, response.text

    odata.sink.offer.assert_called_once()
    fields = odata.sink.offer.call_args.args[2]
    assert fields["event.name"] == "querysource.query.usage"
    assert fields["querysource.operation"] == "odata"
    assert fields["querysource.slug"] == slug
    assert fields["http.response.status_code"] == status
    assert fields["querysource.outcome"] == ("success" if status == 200 else "error")
    for private in (
        _PATH,
        "Sales",
        odata.headers["X-API-KEY"],
        "private-url-key",
        "private-filter",
        "private-provider-error",
    ):
        assert private not in str(odata.sink.offer.call_args)
