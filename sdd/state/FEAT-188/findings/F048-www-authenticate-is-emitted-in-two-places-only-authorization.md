---
id: F048
query_id: "Q060, Q017"
type: grep
intent: "Any existing WWW-Authenticate challenge emission (needed for Power BI AAD discovery)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-009, FW-017]
---

# F048 — WWW-Authenticate is emitted in two places only; `authorization_uri` appears nowhere

## Summary

**[FN-009]** Grep over `navigator_auth/` for `WWW-Authenticate|authorization_uri|resource_metadata` (case-insensitive): (1) `AuthHandler.bearer_challenge` returns `WWW-Authenticate: Bearer resource_metadata="{issuer}/.well-known/oauth-protected-resource"` (RFC 9728) and `AuthHandler.auth_middleware` adds it to every `HTTPUnauthorized` — but only when the request presented a Bearer token (`request['_oauth2_bearer_challenge']`); (2) the OAuth2 AS answers `invalid_client` with `WWW-Authenticate: Basic realm="oauth2"`. No code emits `Bearer authorization_uri=...` or `Bearer realm=...`; the string `authorization_uri` only matches `device_authorization_uri`. The querysource half of this query's path belongs to the querysource codebase lane.

**[FW-017]** Two `WWW-Authenticate` producers exist. (1) `AuthHandler.bearer_challenge` (../navigator-auth/navigator_auth/auth.py L1879-1906, FEAT-095 TASK-044) returns `{"WWW-Authenticate": 'Bearer resource_metadata="{issuer}/.well-known/oauth-protected-resource"'}`, and only when the request presented a bearer (flag `BEARER_CHALLENGE_KEY` set by backends/api.py); `AuthHandler.auth_middleware` (L2190-2209) decorates every `HTTPUnauthorized` leaving the auth path with it and does not clobber a header already set upstream (`if header not in exc.headers`). (2) `Oauth2Provider._invalid_client` (../navigator-auth/navigator_auth/backends/oauth2/backend.py L1298-1312) answers `401` + `WWW-Authenticate: Basic realm="oauth2"` when an OAuth CLIENT failed `client_secret_basic` at the token/introspect endpoints. Neither helps Power BI: an unauthenticated request with no bearer gets no challenge at all from navigator-auth, and nothing emits `Bearer authorization_uri=https://login.microsoftonline.com/...`. There is also no backend that authenticates a resource request from `Authorization: Basic`: `BasicAuth` (../navigator-auth/navigator_auth/backends/basic.py L63-619) is the user/password LOGIN backend (`/api/v1/login`, with an encrypted-credentials handshake and a hard cut of plaintext GET), not per-request HTTP Basic. The "don't clobber" rule is the hook: an OData handler/middleware that raises its own 401 with the Entra challenge will keep it.

## Citations

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1899-1906
  symbol: `AuthHandler.bearer_challenge`
  excerpt: |
            if request is not None:
                try:
                    from .backends.api import BEARER_CHALLENGE_KEY

                    if not request.get(BEARER_CHALLENGE_KEY):
                        return {}
                except Exception:  # pylint: disable=W0703
                    return {}

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1907-1914
  symbol: `AuthHandler.bearer_challenge`
  excerpt: |
            try:
                from .backends.oauth2.backend import issuer_url
                from .backends.oauth2.metadata import WELL_KNOWN_PRM_PATH

                issuer = issuer_url(request)
            except Exception:  # pylint: disable=W0703
                return {}
            return {"WWW-Authenticate": (f'Bearer resource_metadata="{issuer}{WELL_KNOWN_PRM_PATH}"')}

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 2211-2217
  symbol: `AuthHandler.auth_middleware`
  excerpt: |
            try:
                return await self._auth_middleware(request, handler)
            except web.HTTPUnauthorized as exc:
                for header, value in self.bearer_challenge(request).items():
                    if header not in exc.headers:
                        exc.headers[header] = value
                raise

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 35-39
  symbol: `BEARER_CHALLENGE_KEY`
  excerpt: |
    #: FEAT-095 TASK-044 — request key marking a bearer (resource-server) request.
    #: The auth middleware reads it to decide whether a 401 should carry the
    #: RFC 9728 ``WWW-Authenticate: Bearer resource_metadata=...`` challenge, so
    #: session/cookie 401s are not given a bearer challenge they cannot act on.
    BEARER_CHALLENGE_KEY: str = "_oauth2_bearer_challenge"

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 135-141
  symbol: `APIKeyAuth.get_token_info`
  excerpt: |
            if mech == "bearer":
                # FEAT-095 TASK-044: mark this as a bearer request so any 401 the
                # middleware raises from here on carries the resource_metadata
                # challenge — including the revoked-jti rejection below.  The
                # marker leaks nothing about *why* a token failed.
                try:
                    request[BEARER_CHALLENGE_KEY] = True

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1306-1311
  symbol: `Oauth2Provider._invalid_client`
  excerpt: |
            if isinstance(authorization, str) and authorization:
                return JSONResponse(
                    {"error": "invalid_client", "error_description": description},
                    status=401,
                    headers={"WWW-Authenticate": 'Basic realm="oauth2"'},
                )

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 3864-3864
  symbol: `Oauth2Provider.introspect (invalid_client)`
  excerpt: |
    headers={"WWW-Authenticate": 'Basic realm="oauth2"'},

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 423-423
  symbol: `device_authorization_uri (only authorization_uri match)`
  excerpt: |
    self.device_authorization_uri: str = "/oauth2/device_authorization"

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1879-1906
  symbol: `AuthHandler.bearer_challenge`
  wiki_page_id: `navauth::sym:navigator_auth/auth.py#AuthHandler.bearer_challenge`
  score: 0.39
  excerpt: |
    if request is not None:
        from .backends.api import BEARER_CHALLENGE_KEY
        if not request.get(BEARER_CHALLENGE_KEY):
            return {}
    ...
    issuer = issuer_url(request)
    return {"WWW-Authenticate": (f'Bearer resource_metadata="{issuer}{WELL_KNOWN_PRM_PATH}"')}

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 2190-2209
  symbol: `AuthHandler.auth_middleware`
  wiki_page_id: `navauth::sym:navigator_auth/auth.py#AuthHandler.auth_middleware`
  score: 0.32
  excerpt: |
    try:
        return await self._auth_middleware(request, handler)
    except web.HTTPUnauthorized as exc:
        for header, value in self.bearer_challenge(request).items():
            if header not in exc.headers:
                exc.headers[header] = value
        raise

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1298-1312
  symbol: `Oauth2Provider._invalid_client`
  wiki_page_id: `navauth::sym:navigator_auth/backends/oauth2/backend.py#Oauth2Provider._invalid_client`
  score: 0.49
  excerpt: |
    if isinstance(authorization, str) and authorization:
        return JSONResponse(
            {"error": "invalid_client", "error_description": description},
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="oauth2"'},
        )

- path: `../navigator-auth/navigator_auth/backends/basic.py`
  lines: 63-619
  symbol: `BasicAuth`
  wiki_page_id: `navauth::sym:navigator_auth/backends/basic.py#BasicAuth`
  score: 0.01
  excerpt: |
    class BasicAuth(BaseAuthBackend):
        """Basic User/password Authentication."""
        user_attribute: str = "user"
        pwd_atrribute: str = "password"
        _service_name: str = "basic"

- path: `../navigator-auth/tests/test_oauth2_conformance.py`
  symbol: `TestWWWAuthenticateChallenge.test_middleware_does_not_clobber_existing_header`
  wiki_page_id: `navauth::sym:tests/test_oauth2_conformance.py#TestWWWAuthenticateChallenge.test_middleware_does_not_clobber_existing_header`
  score: 0.02
  excerpt: |
    An explicit WWW-Authenticate set upstream is preserved.

- path: `../navigator-auth/tests/test_oauth2_conformance.py`
  symbol: `TestWWWAuthenticateChallenge.test_www_authenticate_challenge`
  wiki_page_id: `navauth::sym:tests/test_oauth2_conformance.py#TestWWWAuthenticateChallenge.test_www_authenticate_challenge`
  score: 0
  excerpt: |
    Bearer 401s point the client at the PRM document.

- path: `../navigator-auth/sdd/tasks/completed/TASK-044-oauth21-conformance.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-044-oauth21-conformance.md`
  score: 0.33
  excerpt: |
    TASK-044: OAuth 2.1 / Claude conformance hardening

- path: `../navigator-auth/sdd/specs/basicauth-hardcut-get-encrypted-credentials.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/basicauth-hardcut-get-encrypted-credentials.spec.md`
  score: 0.27
  excerpt: |
    Feature Specification: BasicAuth — hard cut of plaintext GET and encrypted credentials

## Notes

**[FN-009]** - Useful hook: line 2215 `if header not in exc.headers` — a 401 that ALREADY carries `WWW-Authenticate` is left untouched, so an OData handler/strategy can raise `web.HTTPUnauthorized(headers={'WWW-Authenticate': 'Bearer authorization_uri=https://login.microsoftonline.com/<tenant>/oauth2/authorize'})` and it survives the boundary.
- An unauthenticated request with NO Authorization header never gets a challenge today (the marker is only set for `mech == 'bearer'`); that is exactly the request Power BI's AAD discovery sends first.
- A non-Bearer scheme on a protected route fails earlier with 401 `invalid_token` and no challenge (FN-020).
[cross-lane: type=grep, intent=WWW-Authenticate|authorization_uri in querysource/ (expected absent)]

**[FW-017]** - Ordering risk: the navigator-auth middleware runs BEFORE the handler. For an anonymous request to a protected OData route the 401 is raised inside the middleware, so the Entra `authorization_uri` challenge must be added either by (a) putting the OData routes in the auth exclude list and authenticating inside the OData handler/own middleware, or (b) an outer QuerySource middleware that catches `HTTPUnauthorized` for `/odata/*` and sets the header (it would win because navigator-auth preserves an existing header only if set before its own decoration — order must be verified).
- Caution on option (a): "Routes in the auth exclude list keep skipping the middleware, so a key sent to them is neither used nor recorded" (FW-016) — excluding `/odata/*` disables navigator-auth API-key authorization and its audit there.
- The 401 status for PBAC denials is not used by QuerySource (deny = 404, FW-009); Power BI treats 401 as "re-prompt credentials" and 403/404 as hard errors — the mapping needs an explicit decision.
- BasicAuth's "hard cut of plaintext GET and encrypted credentials" spec means plain username/password over an `Authorization: Basic` header is deliberately not a supported credential transport in navigator-auth.
- [cross-lane: type=grep, intent=AUTH_EXCLUDE_LIST_KEY|exclude_list usage in querysource/ and ../navigator-auth to see how QuerySource routes are excluded today]
- [cross-lane: type=web, intent=exact WWW-Authenticate value Power Query expects today (Bearer authorization_uri vs two-step Bearer realm), brief §4.3 restriction 3]
