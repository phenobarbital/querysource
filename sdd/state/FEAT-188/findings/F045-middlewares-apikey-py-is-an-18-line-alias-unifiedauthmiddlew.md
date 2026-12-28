---
id: F045
query_id: "Q057"
type: read
intent: "API-key middleware (header/query names accepted; Basic-password transport?)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-006]
---

# F045 — middlewares/apikey.py is an 18-line alias: UnifiedAuthMiddleware(APIKeyStrategy()); no Basic transport

## Summary

`apikey_middleware` only instantiates `UnifiedAuthMiddleware` with `APIKeyStrategy`, so the accepted transports are exactly the `x-api-key` header and the `api_key` query parameter (FN-004), validated against the legacy `public.api_keys` table. A key sent as the password of `Authorization: Basic` is not read by this middleware.

## Citations

- path: `../navigator-auth/navigator_auth/middlewares/apikey.py`
  lines: 8-12
  symbol: `apikey_middleware`
  excerpt: |
    class apikey_middleware(UnifiedAuthMiddleware):
        def __init__(
            self,
            user_fn: Optional[Coroutine] = None,
            protected_routes: Optional[tuple] = tuple(),

- path: `../navigator-auth/navigator_auth/middlewares/apikey.py`
  lines: 13-18
  symbol: `apikey_middleware.__init__`
  excerpt: |
        ):
            super().__init__(
                strategy=APIKeyStrategy(),
                user_fn=user_fn,
                protected_routes=protected_routes,
            )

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

## Notes

- Source: wiki page `navauth::file:navigator_auth/middlewares/apikey.py` (the page carries the full 18-line file; no raw read was spent). Line numbers are counted from that content.
- The production API-key path for QuerySource (commit 62850062) is the backend `APIKeyAuth` (FN-007), not this alias.
