---
id: FW-017
query_id: Q017
type: wiki_query
lane: wiki
intent: "Basic auth header handling and WWW-Authenticate challenges in navigator-auth."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-017 — navigator-auth emits only an RFC 9728 Bearer challenge and an OAuth-client Basic challenge; it has no HTTP Basic resource authentication

## Summary

Two `WWW-Authenticate` producers exist. (1) `AuthHandler.bearer_challenge` (../navigator-auth/navigator_auth/auth.py L1879-1906, FEAT-095 TASK-044) returns `{"WWW-Authenticate": 'Bearer resource_metadata="{issuer}/.well-known/oauth-protected-resource"'}`, and only when the request presented a bearer (flag `BEARER_CHALLENGE_KEY` set by backends/api.py); `AuthHandler.auth_middleware` (L2190-2209) decorates every `HTTPUnauthorized` leaving the auth path with it and does not clobber a header already set upstream (`if header not in exc.headers`). (2) `Oauth2Provider._invalid_client` (../navigator-auth/navigator_auth/backends/oauth2/backend.py L1298-1312) answers `401` + `WWW-Authenticate: Basic realm="oauth2"` when an OAuth CLIENT failed `client_secret_basic` at the token/introspect endpoints. Neither helps Power BI: an unauthenticated request with no bearer gets no challenge at all from navigator-auth, and nothing emits `Bearer authorization_uri=https://login.microsoftonline.com/...`. There is also no backend that authenticates a resource request from `Authorization: Basic`: `BasicAuth` (../navigator-auth/navigator_auth/backends/basic.py L63-619) is the user/password LOGIN backend (`/api/v1/login`, with an encrypted-credentials handshake and a hard cut of plaintext GET), not per-request HTTP Basic. The "don't clobber" rule is the hook: an OData handler/middleware that raises its own 401 with the Entra challenge will keep it.

## Citations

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

- Ordering risk: the navigator-auth middleware runs BEFORE the handler. For an anonymous request to a protected OData route the 401 is raised inside the middleware, so the Entra `authorization_uri` challenge must be added either by (a) putting the OData routes in the auth exclude list and authenticating inside the OData handler/own middleware, or (b) an outer QuerySource middleware that catches `HTTPUnauthorized` for `/odata/*` and sets the header (it would win because navigator-auth preserves an existing header only if set before its own decoration — order must be verified).
- Caution on option (a): "Routes in the auth exclude list keep skipping the middleware, so a key sent to them is neither used nor recorded" (FW-016) — excluding `/odata/*` disables navigator-auth API-key authorization and its audit there.
- The 401 status for PBAC denials is not used by QuerySource (deny = 404, FW-009); Power BI treats 401 as "re-prompt credentials" and 403/404 as hard errors — the mapping needs an explicit decision.
- BasicAuth's "hard cut of plaintext GET and encrypted credentials" spec means plain username/password over an `Authorization: Basic` header is deliberately not a supported credential transport in navigator-auth.
- [cross-lane: type=grep, intent=AUTH_EXCLUDE_LIST_KEY|exclude_list usage in querysource/ and ../navigator-auth to see how QuerySource routes are excluded today]
- [cross-lane: type=web, intent=exact WWW-Authenticate value Power Query expects today (Bearer authorization_uri vs two-step Bearer realm), brief §4.3 restriction 3]
