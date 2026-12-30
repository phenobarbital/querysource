---
id: FC-010
query_id: Q010
type: grep
intent: "Does ai-parrot consume querysource[semantic] or querysource.semantic, and in which direction does the dependency run?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-010 — ai-parrot depends on QuerySource (not the reverse) and never uses `querysource[semantic]` or `querysource.semantic`

## Summary

`grep` over `../ai-parrot/packages` and its root `pyproject.toml` finds no `querysource[semantic]`, no `querysource.semantic` import, and a single `sidemantic` string (a test value `engine="sidemantic"` in an audit test). The dependency runs ai-parrot → querysource: `ai-parrot` core requires `querysource>=5.3.0` (plain, no extras) and `ai-parrot-tools[db]` likewise; `ai-parrot-semantic` requires `ai-parrot`. QuerySource's `pyproject.toml` has no ai-parrot dependency. Consequence: QuerySource cannot depend on `ai-parrot-semantic` without a cycle (querysource → ai-parrot-semantic → ai-parrot → querysource); reuse has to be a port/vendoring of the MIT compile core, or a new shared package below both.

## Citations

- path: `../ai-parrot/packages/ai-parrot/pyproject.toml`
  lines: 242-242
  symbol: dependencies
  excerpt: |
    "querysource>=5.3.0",

- path: `../ai-parrot/packages/ai-parrot-tools/pyproject.toml`
  lines: 78-78
  symbol: optional-dependencies.db
  excerpt: |
    db = ["querysource>=5.3.0", "psycopg-binary>=3.2"]

- path: `../ai-parrot/packages/ai-parrot-semantic/pyproject.toml`
  lines: 12-12
  symbol: dependencies
  excerpt: |
    dependencies = ["ai-parrot", "sqlglot>=30.1,<31", "jsonschema>=4.20", "pyyaml>=6"]

- path: `../ai-parrot/packages/ai-parrot-semantic/tests/test_audit.py`
  lines: 79-79
  symbol: only remaining `sidemantic` string
  excerpt: |
    _entry(engine="sidemantic")

- path: `pyproject.toml`
  lines: 121-121
  symbol: dependencies (QuerySource)
  excerpt: |
    "sqlglot>=30.1",

## Notes

- So the AGPL exposure through ai-parrot is indirect only: a deployment would have to install `querysource[semantic]` itself. The inconsistency is one of policy (two sibling projects, opposite decisions) plus the exposure of any QuerySource deployment that installed the extra from 5.2.6–5.4.0.
- QuerySource pins `sqlglot>=30.1` (open upper bound) while ai-parrot-semantic pins `>=30.1,<31` for SQL determinism; a ported compiler with golden SQL tests would want the same narrow pin, in the core dependency list.
