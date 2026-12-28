---
id: F076
query_id: "Q012"
type: wiki_page
intent: "Unified middleware token strategies (JWT / API key / others) and how to plug a new one."
executed_at: 2026-12-27T23:34:54Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FW-012]
---

# F076 — TokenStrategy is a 3-method plug-in contract; the existing strategies do not cover Entra JWKS or Basic-as-key

## Summary

../navigator-auth/navigator_auth/middlewares/strategies.py defines the pluggable contract of the unified auth middleware: `TokenStrategy` (L16-49) with abstract `extract(request) -> (token, scheme)`, abstract `async validate(token, scheme, app) -> payload`, a default `should_enforce(request, protected_routes)` (`request.path in protected_routes`) and a `query_params` frozenset of credentials it may strip. Shipped strategies: `APIKeyStrategy` (L52-104: `x-api-key` header or `api_key` query, validated against `public.api_keys` via `app["authdb"]`), `PlainTokenStrategy` (L107-143: `Authorization`/`auth`/`X-Token`, no validation), `TrocTokenStrategy`, `JWTStrategy` (L175-262: Bearer only, `jwt.decode` with a static `secret_key`/algorithm/issuer — HS256 with Navigator's `SECRET_KEY` by default, no JWKS, no audience check) and `DjangoSessionStrategy`. A new strategy (e.g. Entra bearer with JWKS + audience, or "Basic password = API key") is a subclass implementing the two abstract methods. Note this is the `public.api_keys` path, which FEAT-138 explicitly left unchanged and which is a DIFFERENT key store from `auth.api_keys` used by `APIKeyAuth` (FW-016).

## Citations

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 16-49
  symbol: `TokenStrategy`
  wiki_page_id: `navauth::sym:navigator_auth/middlewares/strategies.py#TokenStrategy`
  excerpt: |
    @abstractmethod
    def extract(self, request: web.Request) -> tuple[str | None, str | None]:
        """Extract token and scheme from the request."""
    @abstractmethod
    async def validate(self, token: str, scheme: str | None, app: web.Application) -> Any:
        """Validate/decode a token and return the payload."""
    def should_enforce(self, request: web.Request, protected_routes: tuple) -> bool:
        return request.path in protected_routes

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 52-104
  symbol: `APIKeyStrategy`
  wiki_page_id: `navauth::sym:navigator_auth/middlewares/strategies.py#APIKeyStrategy`
  excerpt: |
    if "x-api-key" in request.headers:
        return request.headers["x-api-key"].strip(), "api"
    api_key = request.query.get("api_key")
    ...
    "SELECT user_id, name from public.api_keys "
    "WHERE token = $1 "
    "AND (expiration >= extract(epoch from now()) or expiration = 0)",

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 175-262
  symbol: `JWTStrategy`
  wiki_page_id: `navauth::sym:navigator_auth/middlewares/strategies.py#JWTStrategy`
  excerpt: |
    def __init__(self, secret_key: str | None = None, algorithm: str = "HS256", issuer: str | None = None) -> None:
        self._secret = secret_key or SECRET_KEY
        ...
    payload = jwt.decode(
        token,
        self._secret,
        algorithms=[self._algorithm],
        issuer=self._issuer,
    )

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 107-143
  symbol: `PlainTokenStrategy`
  wiki_page_id: `navauth::sym:navigator_auth/middlewares/strategies.py#PlainTokenStrategy`
  excerpt: |
    scheme, token = request.headers["Authorization"].strip().split(" ", 1)
    return token, scheme
    ...
    return {"token": token, "scheme": scheme}   # no cryptographic validation

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  symbol: `TrocTokenStrategy`
  wiki_page_id: `navauth::file:navigator_auth/middlewares/strategies.py`
  excerpt: |
    class TrocTokenStrategy: Enforce access-only v2 on configured routes.

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  symbol: `DjangoSessionStrategy`
  wiki_page_id: `navauth::file:navigator_auth/middlewares/strategies.py`
  excerpt: |
    class DjangoSessionStrategy: Extract x-sessionid header, validate via Redis session lookup.

## Notes

- `JWTStrategy` error mapping is 400 for expired/malformed tokens, not 401 — it would not trigger a client's re-auth and cannot carry the `WWW-Authenticate: Bearer authorization_uri=...` challenge Power BI needs.
- No strategy parses `Authorization: Basic`; `PlainTokenStrategy` would return `scheme="Basic"` with the raw base64 blob unvalidated.
- The wiki page did not show the unified middleware factory itself (how strategies are composed and how `protected_routes` is supplied).
- Two parallel API-key systems exist: `public.api_keys` (this strategy) and `auth.api_keys` (`APIKeyAuth`, per-request authorization with opt-in, expiry and audit). QuerySource uses the latter (FW-008).
- [cross-lane: type=grep, intent=TokenStrategy|JWTStrategy|unified in ../navigator-auth/navigator_auth/middlewares to find the middleware factory and whether QuerySource/navigator-api installs it]

[citation-check: stale] ../navigator-auth/navigator_auth/middlewares/strategies.py — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] ../navigator-auth/navigator_auth/middlewares/strategies.py — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
