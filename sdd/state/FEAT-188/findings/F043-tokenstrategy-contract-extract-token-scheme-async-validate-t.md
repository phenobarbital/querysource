---
id: F043
query_id: "Q055"
type: read
intent: "Token strategies (JWT/API key/…): validate() contract, how to add an Entra bearer strategy."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-004]
---

# F043 — TokenStrategy contract: extract() -> (token, scheme), async validate(token, scheme, app), should_enforce()

## Summary

`TokenStrategy` is an ABC with `query_params` (frozenset of query params to strip), `extract(request) -> (token|None, scheme|None)`, `async validate(token, scheme, app) -> payload` (must raise `web.HTTPForbidden`/`HTTPUnauthorized`) and `should_enforce(request, protected_routes)` (default: exact path match). Concrete strategies: `APIKeyStrategy` (`x-api-key` header or `api_key` query, legacy table `public.api_keys`), `PlainTokenStrategy`, `TrocTokenStrategy`, `JWTStrategy` (only `Authorization: Bearer` or `?auth=`, HS256 with `SECRET_KEY`, issuer `AUTH_TOKEN_ISSUER`), `DjangoSessionStrategy`. There is NO Entra/JWKS strategy and none reads `Authorization: Basic`. A new `EntraBearerStrategy(TokenStrategy)` plugs in cleanly: `extract` returns the Bearer token, `validate` does the JWKS/aud/iss/tid/appid checks and raises `web.HTTPUnauthorized(headers={'WWW-Authenticate': ...})`.

## Citations

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 29-29
  symbol: `TokenStrategy.query_params`
  excerpt: |
        query_params: frozenset = frozenset()

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 31-40
  symbol: `TokenStrategy.extract / validate`
  excerpt: |
        @abstractmethod
        def extract(self, request: web.Request) -> tuple[str | None, str | None]:
            """Extract token and scheme from the request.

            Returns:
                (token, scheme) tuple. Both None if no credentials found.
            """

        @abstractmethod
        async def validate(self, token: str, scheme: str | None, app: web.Application) -> Any:

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 47-49
  symbol: `TokenStrategy.should_enforce`
  excerpt: |
        def should_enforce(self, request: web.Request, protected_routes: tuple) -> bool:
            """Whether auth is required for this request."""
            return request.path in protected_routes

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 63-70
  symbol: `APIKeyStrategy.extract`
  excerpt: |
        def extract(self, request: web.Request) -> tuple[str | None, str | None]:
            """Extract the API key and return scheme ``"api"``."""
            if "x-api-key" in request.headers:
                return request.headers["x-api-key"].strip(), "api"
            api_key = request.query.get("api_key")
            if api_key:
                return api_key.strip(), "api"
            return None, None

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 87-95
  symbol: `APIKeyStrategy.validate`
  excerpt: |
            try:
                db = app["authdb"]
                async with await db.acquire() as conn:
                    payload = await conn.fetch_one(
                        "SELECT user_id, name from public.api_keys "
                        "WHERE token = $1 "
                        "AND (expiration >= extract(epoch from now()) or expiration = 0)",
                        token,
                    )

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 209-218
  symbol: `JWTStrategy.extract`
  excerpt: |
            if "Authorization" in request.headers:
                try:
                    scheme, token = request.headers["Authorization"].strip().split(" ", 1)
                except ValueError:
                    return None, None
                if scheme != "Bearer":
                    return None, None
                return token, scheme
            token = request.query.get("auth")
            return (token, None) if token else (None, None)

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 235-241
  symbol: `JWTStrategy.validate`
  excerpt: |
            try:
                payload = jwt.decode(
                    token,
                    self._secret,
                    algorithms=[self._algorithm],
                    issuer=self._issuer,
                )

- path: `../navigator-auth/navigator_auth/middlewares/strategies.py`
  lines: 245-252
  symbol: `JWTStrategy.validate`
  excerpt: |
            except jwt.DecodeError as err:
                raise web.HTTPBadRequest(
                    reason=f"JWT: Invalid Token: {err}"
                ) from err
            except jwt.ExpiredSignatureError as err:
                raise web.HTTPBadRequest(
                    reason=f"JWT: Expired Token or bad signature: {err}"
                ) from err

## Notes

- `JWTStrategy.validate` maps expired/invalid tokens to `HTTPBadRequest` (400), not 401 — it cannot act as a Power BI challenge source.
- `APIKeyStrategy` is NOT the FEAT-138 key model: it looks up `public.api_keys.token` with an epoch `expiration`, while the backend `APIKeyAuth` (FN-007) uses `auth.api_keys`. Transport names differ too (`api_key` query here vs `apikey` in the backend).
- Each `UnifiedAuthMiddleware` holds one strategy (FN-005); there is no built-in chaining/ordering of several strategies.
