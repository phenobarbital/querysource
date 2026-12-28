---
id: F012
query_id: Q012
type: git_log
intent: "What changed recently on these paths?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F012 — recent history on key and multiquery paths

## Summary

Commit 62850062 (2026-12-27) scoped navigator-auth 1.0 API keys to stored queries and deliberately left MultiQuery out. Commit 4537e623 (2026-12-03) fixed caller identity for per-user filtering.

## Citations

- path: `querysource/handlers/tenant.py`
  lines: 292
  symbol: `TenantQueryHandler.service_query`
  excerpt: |
                    raise web.HTTPForbidden()

## Notes

Commits: 62850062, 57b2b0f1, 5f4519d0, fa0d28b9, 4537e623.
