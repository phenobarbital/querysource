---
id: F003
query_id: Q003
type: read
intent: "Does caller identity reach MultiQS and its children?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F003 — handler builds multiqs without request or principal

## Summary

The handler passes user_session and identity_context, but neither request= nor principal=. Children are created with self._request and self._principal, both None on this path, so QueryObject resolves neither a session nor a principal for them.

## Citations

- path: `querysource/handlers/multi.py`
  lines: 517-528
  symbol: `QueryHandler.query`
  excerpt: |
            qs = MultiQS(
                slug=slug,
                queries=_queries,
                files=_files,
                query=options,
                conditions=data,
                user_session=_user_session,
                identity_context=SourceIdentityContext.from_request(request, _user_session),

- path: `querysource/queries/multi/__init__.py`
  lines: 747
  symbol: `MultiQS.query`
  excerpt: |
                            principal=self._principal,

- path: `querysource/queries/obj.py`
  lines: 145
  symbol: `QueryObject.build_provider`
  excerpt: |
                        "principal": self._principal,

## Notes

FEAT-184 per-user filters depend on that principal.
