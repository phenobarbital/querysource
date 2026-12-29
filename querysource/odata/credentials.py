"""Power BI challenge and credential binding for the OData routes."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus
from typing import Any

from aiohttp import web
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_auth.decorators import allow_apikeys
from pydantic import BaseModel

from .. import conf
from ..auth.request_gate import seed_user_session
from .errors import ODataError

try:  # navigator-auth FEAT-144 (coordinated release); absent on older versions.
    from navigator_auth.decorators import allow_basic_apikeys

    BASIC_KEYS_AVAILABLE = True
except ImportError:
    allow_basic_apikeys = None
    BASIC_KEYS_AVAILABLE = False
try:
    from navigator_auth.conf import AUTH_MECHANISM_ENTRA
    from navigator_auth.decorators import allow_entra_bearer

    ENTRA_AVAILABLE = True
except ImportError:
    AUTH_MECHANISM_ENTRA = None
    allow_entra_bearer = None
    ENTRA_AVAILABLE = False

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
ODATA_PREFIX: str = "/odata"
_STATUS_KINDS: dict[int, str] = {
    400: "parse",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    503: "unavailable",
}
_STATUS_MESSAGES: dict[int, str] = {401: "Authentication required", 403: "Forbidden"}
_KEPT_HEADERS: tuple[str, ...] = ("Allow", "Retry-After")
logger = logging.getLogger(__name__)


class ODataIdentity(BaseModel, frozen=True):
    """Verified caller of an OData request."""

    mechanism: str
    user_id: int | str
    claims: Mapping[str, Any]


def opt_in(handler: Any) -> Any:
    """Mark a handler for header keys and every installed companion transport."""
    handler = allow_apikeys(handler)
    if BASIC_KEYS_AVAILABLE and allow_basic_apikeys is not None:
        handler = allow_basic_apikeys(handler)
    if ENTRA_AVAILABLE and allow_entra_bearer is not None:
        handler = allow_entra_bearer(handler)
    return handler


def is_odata_path(path: str) -> bool:
    """Return whether ``path`` is the OData root or one of its descendants."""
    return path == ODATA_PREFIX or path.startswith(ODATA_PREFIX + "/")


def challenge_headers() -> dict[str, str]:
    """Return the Power BI bearer challenge header."""
    return {"WWW-Authenticate": f'Bearer authorization_uri="{conf.ODATA_AUTHORIZATION_URI}"'}


def has_credentials(request: web.Request) -> bool:
    """Return whether the request carries a credential navigator-auth can inspect."""
    if request.headers.getall("X-API-KEY", []):
        return True
    if request.cookies:
        return True
    authorization = request.headers.get("Authorization", "")
    if not authorization:
        return False
    return bool(authorization.partition(" ")[2].strip())


def _error_response(status: int, *, challenge: bool = False, source: Mapping[str, str] | None = None) -> web.Response:
    """Build the OData envelope of an HTTP failure.

    Args:
        status: HTTP status of the failure, sent unchanged.
        challenge: Whether to add the bearer challenge.
        source: Headers of the replaced response; only ``_KEPT_HEADERS`` are copied.

    Returns:
        A response with fixed text, carrying nothing else from the replaced one.
    """
    kind = _STATUS_KINDS.get(status, "parse" if status < 500 else "execution")
    message = _STATUS_MESSAGES.get(status)
    if message is None:
        try:
            message = HTTPStatus(status).phrase
        except ValueError:  # a non-standard status has no phrase
            message = "Request failed"
    headers = {"OData-Version": "4.0", "Content-Type": "application/json;odata.metadata=minimal;charset=utf-8"}
    if source is not None:
        headers.update({name: source[name] for name in _KEPT_HEADERS if name in source})
    if challenge:
        headers.update(challenge_headers())
    payload = web.json_response(ODataError(kind, message).to_dict()).body
    return web.Response(body=payload, status=status, headers=headers)


@web.middleware
async def odata_challenge_middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
    """Reject URL keys, issue challenges and envelope every OData HTTP failure."""
    if not is_odata_path(request.path):
        return await handler(request)

    if "apikey" in request.query:
        return _error_response(403)

    keys = request.headers.getall("X-API-KEY", [])
    if (keys and (len(keys) != 1 or not keys[0].strip())) or not has_credentials(request):
        return _error_response(401, challenge=True)

    try:
        response = await handler(request)
    except web.HTTPException as exc:
        if exc.status < 400:
            raise
        response = exc
    else:
        if response.status < 400 or (response.status not in (401, 403) and "OData-Version" in response.headers):
            return response
    return _error_response(response.status, challenge=response.status == 401, source=response.headers)


def bind_identity(request: web.Request) -> ODataIdentity:
    """Read verified request state and seed ``request['user_session']``."""
    mechanism = request.get(AUTH_MECHANISM_KEY)
    data = request.get("userdata")
    claims = data.get(AUTH_SESSION_OBJECT) if isinstance(data, dict) else None

    if mechanism == AUTH_MECHANISM_APIKEY or "X-API-KEY" in request.headers:
        if (
            mechanism != AUTH_MECHANISM_APIKEY
            or request.get("authenticated") is not True
            or ("X-API-KEY" in request.headers and not request.headers.get("X-API-KEY"))
            or not isinstance(claims, dict)
            or not claims.get("user_id")
        ):
            raise web.HTTPUnauthorized()
        if request.app.get("security") is None or request.app.get("policy_evaluator") is None:
            raise web.HTTPForbidden()
        seed_user_session(request, claims)
        return ODataIdentity(mechanism=AUTH_MECHANISM_APIKEY, user_id=claims["user_id"], claims=claims)

    if ENTRA_AVAILABLE and mechanism == AUTH_MECHANISM_ENTRA:
        entra_claims = request.get("entra_claims")
        if not isinstance(entra_claims, Mapping) or not entra_claims.get("tid") or not entra_claims.get("oid"):
            raise web.HTTPUnauthorized()
        if not isinstance(claims, dict) or not claims.get("user_id"):
            raise web.HTTPUnauthorized()
        seed_user_session(request, claims, username=claims.get("username") or entra_claims.get("preferred_username"))
        return ODataIdentity(mechanism=AUTH_MECHANISM_ENTRA, user_id=claims["user_id"], claims=entra_claims)

    session = request.get("user_session")
    if not isinstance(session, Mapping):
        raise web.HTTPUnauthorized()
    session_claims = session.get(AUTH_SESSION_OBJECT, session.get("userinfo", session))
    if not isinstance(session_claims, Mapping):
        raise web.HTTPUnauthorized()
    user_id = session_claims.get("user_id", session.get("user_id"))
    if not user_id or not mechanism:
        raise web.HTTPUnauthorized()
    return ODataIdentity(mechanism=str(mechanism), user_id=user_id, claims=session_claims)
