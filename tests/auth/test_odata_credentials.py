"""Tests for OData credential challenge and identity binding."""

import json

import pytest
from aiohttp import web
from multidict import CIMultiDict, CIMultiDictProxy
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT

from querysource.odata.credentials import (
    AUTH_MECHANISM_ENTRA,
    BASIC_KEYS_AVAILABLE,
    ENTRA_AVAILABLE,
    bind_identity,
    challenge_headers,
    has_credentials,
    odata_challenge_middleware,
    opt_in,
)


class FakeRequest(dict):
    """Small request-state object for credential unit tests."""

    def __init__(self, *, path="/odata/", query=None, headers=None, cookies=None, app=None):
        super().__init__()
        self.path = path
        self.query = query or {}
        self.headers = CIMultiDictProxy(CIMultiDict(headers or {}))
        self.cookies = cookies or {}
        self.app = app or {}


def test_challenge_no_credentials(monkeypatch):
    from querysource import conf

    monkeypatch.setattr(conf, "ODATA_AUTHORIZATION_URI", "https://login.example.test/authorize")
    request = FakeRequest()
    assert not has_credentials(request)
    response = _run(odata_challenge_middleware(request, lambda _: _unexpected()))
    assert response.status == 401
    assert response.headers["WWW-Authenticate"] == challenge_headers()["WWW-Authenticate"]
    assert json.loads(response.text)["error"]["code"] == "unauthorized"


def test_bind_identity_apikey():
    claims = {"user_id": 7, "username": "alice"}
    request = FakeRequest(headers={"X-API-KEY": "key"}, app={"security": object(), "policy_evaluator": object()})
    request.update(
        {AUTH_MECHANISM_KEY: AUTH_MECHANISM_APIKEY, "userdata": {AUTH_SESSION_OBJECT: claims}, "authenticated": True}
    )
    identity = bind_identity(request)
    assert identity.user_id == 7
    assert request["user_session"] == {
        "user_id": 7,
        "username": "alice",
        "userinfo": claims,
        AUTH_SESSION_OBJECT: claims,
    }


def test_odata_url_key_rejected():
    request = FakeRequest(query={"apikey": "valid"})
    response = _run(odata_challenge_middleware(request, lambda _: _unexpected()))
    assert response.status == 403
    assert json.loads(response.text)["error"]["code"] == "forbidden"


def test_odata_transport_opt_in():
    def handler(_request):
        return None

    marked = opt_in(handler)
    assert marked.__allow_apikeys__ is True
    if not BASIC_KEYS_AVAILABLE:
        assert not hasattr(marked, "__allow_basic_apikeys__")
    if not ENTRA_AVAILABLE:
        assert not hasattr(marked, "__allow_entra_bearer__")


@pytest.mark.skipif(not BASIC_KEYS_AVAILABLE, reason="navigator-auth Basic API-key transport is unavailable")
def test_odata_basic_key():
    """The companion marker enables Basic API-key transport only when exported."""
    assert hasattr(opt_in(lambda _request: None), "__allow_basic_apikeys__")


@pytest.mark.skipif(not ENTRA_AVAILABLE, reason="navigator-auth Entra transport is unavailable")
def test_odata_entra_bearer():
    """The companion marker enables Entra bearer transport only when exported."""
    assert hasattr(opt_in(lambda _request: None), "__allow_entra_bearer__")


@pytest.mark.skipif(not ENTRA_AVAILABLE, reason="navigator-auth Entra transport is unavailable")
def test_odata_entra_subject():
    """An Entra identity is bound from the verified subject pair and user state."""
    from querysource.odata.credentials import AUTH_MECHANISM_ENTRA

    claims = {"user_id": 9, "username": "alice"}
    request = FakeRequest()
    request.update(
        {
            AUTH_MECHANISM_KEY: AUTH_MECHANISM_ENTRA,
            "userdata": {AUTH_SESSION_OBJECT: claims},
            "entra_claims": {"tid": "tenant", "oid": "object", "preferred_username": "alice@example.test"},
        }
    )
    assert bind_identity(request).user_id == 9


def test_odata_oauth_user():
    """A verified Navigator bearer owner is returned from the existing session."""
    request = FakeRequest()
    request.update(
        {
            AUTH_MECHANISM_KEY: "bearer",
            "user_session": {AUTH_SESSION_OBJECT: {"user_id": 12, "username": "bob"}},
        }
    )
    assert bind_identity(request).user_id == 12


@pytest.mark.parametrize("authorization", ["", "Bearer", "Bearer "])
def test_empty_authorization_is_challenged(authorization):
    request = FakeRequest(headers={"Authorization": authorization})
    response = _run(odata_challenge_middleware(request, lambda _: _unexpected()))
    assert response.status == 401
    assert response.headers["WWW-Authenticate"] == challenge_headers()["WWW-Authenticate"]


@pytest.mark.parametrize("raised", [True, False])
def test_downstream_401_gets_challenge(raised):
    async def handler(_request):
        other = {"WWW-Authenticate": "Bearer realm=navigator"}
        if raised:
            raise web.HTTPUnauthorized(headers=other)
        return web.Response(status=401, headers=other)

    response = _run(odata_challenge_middleware(FakeRequest(headers={"X-API-KEY": "key"}), handler))
    assert response.status == 401
    assert response.headers.getall("WWW-Authenticate") == [challenge_headers()["WWW-Authenticate"]]
    assert response.headers["OData-Version"] == "4.0"


def test_non_odata_path_untouched():
    async def handler(_request):
        return web.Response(text="ok")

    response = _run(odata_challenge_middleware(FakeRequest(path="/odatax", query={"apikey": "k"}), handler))
    assert response.status == 200


def test_bind_identity_apikey_requires_pbac():
    request = FakeRequest(headers={"X-API-KEY": "key"})
    request.update(
        {
            AUTH_MECHANISM_KEY: AUTH_MECHANISM_APIKEY,
            "userdata": {AUTH_SESSION_OBJECT: {"user_id": 7}},
            "authenticated": True,
        }
    )
    with pytest.raises(web.HTTPForbidden):
        bind_identity(request)


def test_refusals_do_not_log_secrets(caplog):
    caplog.set_level("DEBUG")
    for request in (
        FakeRequest(query={"apikey": "secret-url-key"}),
        FakeRequest(headers={"X-API-KEY": " "}, query={}),
    ):
        _run(odata_challenge_middleware(request, lambda _: _unexpected()))
    assert "secret-url-key" not in caplog.text


@pytest.mark.parametrize("raised", [True, False])
@pytest.mark.parametrize(
    ("status_class", "status", "code", "message"),
    [
        (web.HTTPBadRequest, 400, "parse", "Bad Request"),
        (web.HTTPNotFound, 404, "not_found", "Not Found"),
        (web.HTTPServiceUnavailable, 503, "unavailable", "Service Unavailable"),
        (web.HTTPBadGateway, 502, "execution", "Bad Gateway"),
    ],
)
def test_downstream_error_envelope(raised, status_class, status, code, message):
    async def handler(_request):
        other = {"Retry-After": "30", "X-Internal": "secret-header"}
        if raised:
            raise status_class(text="secret-body", headers=other)
        return web.Response(status=status, text="secret-body", headers=other)

    response = _run(odata_challenge_middleware(FakeRequest(headers={"X-API-KEY": "key"}), handler))
    assert response.status == status
    assert response.headers["OData-Version"] == "4.0"
    assert response.headers["Retry-After"] == "30"
    assert "X-Internal" not in response.headers
    assert "WWW-Authenticate" not in response.headers
    assert json.loads(response.text) == {"error": {"code": code, "message": message}}


@pytest.mark.parametrize("raised", [True, False])
def test_downstream_405_keeps_allow(raised):
    async def handler(_request):
        if raised:
            raise web.HTTPMethodNotAllowed("POST", ["GET", "HEAD"])
        return web.Response(status=405, headers={"Allow": "GET,HEAD"})

    response = _run(odata_challenge_middleware(FakeRequest(headers={"X-API-KEY": "key"}), handler))
    assert response.status == 405
    assert response.headers["Allow"] == "GET,HEAD"
    assert response.headers["OData-Version"] == "4.0"
    assert json.loads(response.text)["error"]["code"] == "method_not_allowed"


@pytest.mark.parametrize(("status", "code"), [(418, "parse"), (599, "execution")])
def test_unmapped_status_is_kept(status, code):
    async def handler(_request):
        return web.Response(status=status, text="secret-body")

    response = _run(odata_challenge_middleware(FakeRequest(headers={"X-API-KEY": "key"}), handler))
    assert response.status == status
    assert json.loads(response.text)["error"]["code"] == code
    assert "secret-body" not in response.text


def test_downstream_redirect_is_reraised():
    async def handler(_request):
        raise web.HTTPFound("/elsewhere")

    with pytest.raises(web.HTTPFound):
        _run(odata_challenge_middleware(FakeRequest(headers={"X-API-KEY": "key"}), handler))


def test_odata_response_returned_unchanged():
    original = web.Response(status=404, text="already enveloped", headers={"OData-Version": "4.0"})

    async def handler(_request):
        return original

    response = _run(odata_challenge_middleware(FakeRequest(headers={"X-API-KEY": "key"}), handler))
    assert response is original


def _run(awaitable):
    import asyncio

    return asyncio.run(awaitable)


async def _unexpected():
    raise AssertionError("downstream handler must not run")
