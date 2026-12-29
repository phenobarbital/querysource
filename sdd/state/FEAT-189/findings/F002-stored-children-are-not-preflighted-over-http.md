---
id: F002
query_id: Q002
type: read
intent: "Does the HTTP preflight check the children of a stored MultiQuery?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F002 — stored children are not preflighted over http

## Summary

No. With a slug, QueryHandler.query sets _queries and _files to empty dicts, so _preflight_multiquery and _preflight_multiquery_owned receive empty lists, and write_access is False because it requires "not slug". Stored children, files, raw SQL, hooks and write steps are therefore not authorised at HTTP level for any caller, sessions included. The parent slug is checked only on routes that go through TenantQueryHandler._prepare. The v3 routes call QueryHandler.query directly, so there not even the parent slug is checked.

## Citations

- path: `querysource/handlers/multi.py`
  lines: 411-413
  symbol: `QueryHandler.query`
  excerpt: |
                _queries = {}
                _files = {}
                data = options

- path: `querysource/handlers/multi.py`
  lines: 467-493
  symbol: `QueryHandler.query`
  excerpt: |
            ## Step 1: PBAC pre-flight (all-or-nothing) before thread fan-out.
            # Detect raw inline query: any non-slug, non-file/source query component.
            _has_raw = bool(
                not slug and not _queries and not _files and not _sources
            ) or bool(
                isinstance(options, dict) and options.get('query') and
                not _queries and not _files and not slug
            )

- path: `querysource/handlers/multi.py`
  lines: 32-34
  symbol: `QueryHandler._preflight_multiquery`
  excerpt: |
        async def _preflight_multiquery(
            self,
            request: web.Request,

## Notes

Corrected on 2026-12-28 (parent slug on v3). Reproduced in-process with fakes: a deny-all guardian was never consulted. Not run against a server.
