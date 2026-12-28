---
id: F004
query_id: Q004
type: read
intent: "What does the library preflight cover?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F004 — principal preflight exists but is skipped and incomplete

## Summary

_preflight_principal runs after the stored definition is loaded, so it sees the real children. It is a no-op without a principal. It checks child slugs, files, WRITE_DESTINATIONS steps, hooks and raw children. It does not check self._sources, nor any other Output step.

## Citations

- path: `querysource/queries/multi/__init__.py`
  lines: 429-479
  symbol: `MultiQS._preflight_principal`
  excerpt: |
        async def _preflight_principal(self) -> None:
            """With a principal: enforce slug:execute for every stored child slug in self._queries,
            slug:execute for every self._files entry, and raw_query:execute once when any child
            carries an inline 'query'. Any deny raises QueryAccessDenied before any child runs.
            No-op when self._principal is None.
            """
            if self._principal is None:
                return

- path: `querysource/queries/multi/__init__.py`
  lines: 93
  symbol: `WRITE_DESTINATIONS`
  excerpt: |
    WRITE_DESTINATIONS: frozenset[str] = frozenset({"TableDelete", "ExecuteSQL"})
