---
id: F011
query_id: Q011
type: read
intent: "Which tests and documents fix today behaviour?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F011 — tests and docs that pin the current boundary

## Summary

test_key_cannot_dispatch_stored_multi pins the 403, and test_key_restrictions pins that only the v1 service route is key-enabled. HARDENING.md states MultiQuery is out of key scope, stored ones included. query_middleware rejects keys on handlers without the opt-in marker and audits usage.

## Citations

- path: `tests/auth/test_service_apikey.py`
  lines: 121-123
  symbol: `test_key_cannot_dispatch_stored_multi`
  excerpt: |
    async def test_key_cannot_dispatch_stored_multi(service: SimpleNamespace) -> None:
        """A stored pipeline cannot be invoked through the opted-in slug route."""
        service.definition.runtime.provider = "multi"

- path: `tests/auth/test_service_apikey.py`
  lines: 103-105
  symbol: `test_key_restrictions`
  excerpt: |
    async def test_key_restrictions(service: SimpleNamespace) -> None:
        """Only GET and POST of service slugs have the backend opt-in marker."""
        routes = service.client.server.app.router.routes()

- path: `policies/HARDENING.md`
  lines: 330
  symbol: `HARDENING`
  excerpt: |
    Executor, MultiQuery (incluso guardado), las rutas de otros tenants y el acceso

- path: `querysource/queries/query_log.py`
  lines: 108
  symbol: `query_middleware`
  excerpt: |
                if "apikey" in request.query or (keys and not getattr(endpoint, "__allow_apikeys__", False)):
