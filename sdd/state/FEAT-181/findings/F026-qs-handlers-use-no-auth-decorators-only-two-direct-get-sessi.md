---
id: F026
query_id: "Q044"
type: grep
intent: "How handlers require auth today (decorators / session lookups)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-026]
---

# F026 — QS handlers use no auth decorators; only two direct get_session() calls

## Summary

The pattern `@(is_authenticated|user_session|allowed_|apikey_required)|get_session\(|AuthHandler` over `querysource/handlers/*.py` and `querysource/services.py` matches only two lines, both direct `get_session(...)` calls (`handlers/log.py:72`, `handlers/manager.py:65`). No handler is decorated with `@is_authenticated` / `@user_session` / `@allowed_*`, and `AuthHandler` is never instantiated in these files. Authentication is therefore entirely the navigator-auth middleware installed by the host application; QS handlers perform authorization only, through `AbstractHandler._enforce_pbac` / `_enforce_owned_slug` (FC-018) and the describe `_principal` check (FC-009). The one navigator-auth decorator in use is `@allow_apikeys()` on `TenantQueryHandler.service_query` (not matched by the plan's pattern).

## Citations

- path: `querysource/handlers/log.py`
  lines: 72
  symbol: `get_session`
  excerpt: |
    querysource/handlers/log.py:72:            return await get_session(request)

- path: `querysource/handlers/manager.py`
  lines: 65
  symbol: `get_session`
  excerpt: |
    querysource/handlers/manager.py:65:            session = await get_session(self.request, new=False)

- path: `querysource/handlers/tenant.py`
  lines: 276-277
  symbol: `TenantQueryHandler.service_query (@allow_apikeys)`
  excerpt: |
        @allow_apikeys()
        async def service_query(self, request: web.Request) -> web.StreamResponse:

- path: `querysource/handlers/abstract.py`
  lines: 7-8
  symbol: `imports (BaseHandler, navigator_session)`
  excerpt: |
    from navigator.views import BaseHandler
    from navigator_session import SessionData, get_session

## Notes

- Where the navigator-auth middleware is attached to the aiohttp app is outside `querysource/services.py` L139-262/396-505 (not seen there) — it is the host app's job [cross-lane: type=codebase-navauth, intent=how AuthHandler.setup installs middlewares, which routes are excluded, and what an unauthenticated request receives (401/403) before reaching a QS handler].

[citation-check: stale] querysource/handlers/log.py:72 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/handlers/manager.py:65 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
