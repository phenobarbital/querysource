---
id: F001
query_id: Q001
type: read
intent: "Where are API keys stopped for a stored MultiQuery?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F001 — keyed stored multi is rejected at one gate

## Summary

service_query is the only key-enabled execution handler. It verifies the key claims, requires an active PBAC guardian and evaluator, and delegates to query(). query() raises 403 when the definition provider is multi and the request was authenticated by key. The parent slug:execute check has already run in _prepare.

## Citations

- path: `querysource/handlers/tenant.py`
  lines: 277-304
  symbol: `TenantQueryHandler.service_query`
  excerpt: |
        async def service_query(self, request: web.Request) -> web.StreamResponse:
            """Allow verified API keys only for single stored queries in the default store."""
            keyed = request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY
            if keyed or "X-API-KEY" in request.headers:
                data = request.get("userdata")
                claims = data.get(AUTH_SESSION_OBJECT) if isinstance(data, dict) else None
                if (
                    not keyed

- path: `querysource/handlers/tenant.py`
  lines: 325-330
  symbol: `TenantQueryHandler.query`
  excerpt: |
                if is_multi:
                    if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
                        raise web.HTTPForbidden()
                    from .multi import QueryHandler

                    return await QueryHandler().query(request)

- path: `querysource/handlers/tenant.py`
  lines: 200-202
  symbol: `TenantQueryHandler._prepare`
  excerpt: |
        async def _prepare(self, request: web.Request) -> tuple[LoadedDefinition, bool]:
            """Resolve tenant, authorize, load and classify the stored slug.
