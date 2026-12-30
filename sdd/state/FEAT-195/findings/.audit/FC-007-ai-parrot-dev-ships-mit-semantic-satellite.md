---
id: FC-007
query_id: Q007
type: tree
intent: "What semantic-layer code exists on ai-parrot dev today?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-007 — ai-parrot `dev` ships a complete MIT satellite `ai-parrot-semantic` (≈9.6k lines) with the native compiler already in place

## Summary

On the checked-out `dev` of `../ai-parrot`, `packages/ai-parrot-semantic/` exists with 43 Python source modules (≈9,626 lines) and ≈60 test modules. The native sqlglot compiler **is on dev** (`engines/native.py`, 541 lines), next to a typed model graph (`model.py`), loader with Ossie lowering (`loader.py`), vendored Ossie 0.1.1 JSON Schema (`schemas/ossie-0.1.1.schema.json`), governance (`governance/{pbac,rls,masking,guard,lineage,pipeline}.py`), policy, audit, cache, catalog, execution, toolkit and an `accounting/` sub-package. The package is declared `license = "MIT"` and depends on `ai-parrot`, `sqlglot>=30.1,<31`, `jsonschema>=4.20`, `pyyaml>=6`; no sidemantic anywhere.

## Citations

- path: `../ai-parrot/packages/ai-parrot-semantic/pyproject.toml`
  lines: 5-16
  symbol: `[project]`
  excerpt: |
    name = "ai-parrot-semantic"
    requires-python = ">=3.11.5,<3.14"
    license = "MIT"
    dependencies = ["ai-parrot", "sqlglot>=30.1,<31", "jsonschema>=4.20", "pyyaml>=6"]
    [project.optional-dependencies]
    duckdb = ["duckdb>=1.0"]
    bigquery = ["google-cloud-bigquery>=3.30"]

- path: `../ai-parrot/packages/ai-parrot-semantic/README.md`
  lines: 1-22
  symbol: README
  excerpt: |
    MIT satellite: native sqlglot compilation and ai-parrot governance.
    The current native compiler supports declared metrics, dimensions, time grains,
    declared one-to-many joins with fan-out rejection, filtered measures, and
    derived metrics.

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/`
  lines: 1-1
  symbol: tree
  excerpt: |
    engines/{__init__,native}.py   model.py  models.py  loader.py  ossie.py  policy.py
    governance/{pbac,rls,masking,guard,lineage,pipeline}.py
    audit.py cache.py catalog.py context.py errors.py execution.py results.py toolkit.py
    bootstrap.py handoff.py dataset_source.py  accounting/…  schemas/ossie-0.1.1.schema.json

## Notes

- Tests present for the pieces of interest: `tests/test_native_compiler.py`, `test_native_extensions.py`, `test_model_graph.py`, `test_loader.py`, `test_ossie.py`, `test_rls_pushdown.py`.
- `[cross-lane: type=git_log, intent=confirm merge commit/PR and date that landed packages/ai-parrot-semantic on ai-parrot dev]`
