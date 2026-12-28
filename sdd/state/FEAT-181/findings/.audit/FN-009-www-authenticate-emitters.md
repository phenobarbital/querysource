---
id: FN-009
query_id: Q060
type: grep
intent: "Any existing WWW-Authenticate challenge emission (needed for Power BI AAD discovery)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: 1200
parent_id: null
depth: 0
---

# FN-009 — WWW-Authenticate is emitted in two places only; `authorization_uri` appears nowhere

## Summary

Grep over `navigator_auth/` for `WWW-Authenticate|authorization_uri|resource_metadata` (case-insensitive): (1) `AuthHandler.bearer_challenge` returns `WWW-Authenticate: Bearer resource_metadata="{issuer}/.well-known/oauth-protected-resource"` (RFC 9728) and `AuthHandler.auth_middleware` adds it to every `HTTPUnauthorized` — but only when the request presented a Bearer token (`request['_oauth2_bearer_challenge']`); (2) the OAuth2 AS answers `invalid_client` with `WWW-Authenticate: Basic realm="oauth2"`. No code emits `Bearer authorization_uri=...` or `Bearer realm=...`; the string `authorization_uri` only matches `device_authorization_uri`. The querysource half of this query's path belongs to the querysource codebase lane.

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

## Notes

- Useful hook: line 2215 `if header not in exc.headers` — a 401 that ALREADY carries `WWW-Authenticate` is left untouched, so an OData handler/strategy can raise `web.HTTPUnauthorized(headers={'WWW-Authenticate': 'Bearer authorization_uri=https://login.microsoftonline.com/<tenant>/oauth2/authorize'})` and it survives the boundary.
- An unauthenticated request with NO Authorization header never gets a challenge today (the marker is only set for `mech == 'bearer'`); that is exactly the request Power BI's AAD discovery sends first.
- A non-Bearer scheme on a protected route fails earlier with 401 `invalid_token` and no challenge (FN-020).
[cross-lane: type=grep, intent=WWW-Authenticate|authorization_uri in querysource/ (expected absent)]
