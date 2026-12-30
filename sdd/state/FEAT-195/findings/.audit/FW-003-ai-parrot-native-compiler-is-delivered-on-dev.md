---
id: FW-003
query_id: Q015
type: wiki_query
intent: "ai-parrot FEAT-738 and SemaFlow status in the parrot plane"
executed_at: 2026-12-30T00:07:42Z
duration_ms: 0
parent_id: null
depth: 2
---

# FW-003 — ai-parrot's sidemantic-free semantic layer is delivered: MIT package with a self-contained sqlglot compile path

## Summary

On ai-parrot `dev` the satellite `packages/ai-parrot-semantic` exists (version 3.1.3, `license = "MIT"`) and the FEAT-704 task index is closed (`completed_at` 2026-10-26, tasks `done`/`verified`). The compile path is `model.py` (frozen Pydantic graph, 396 lines), `loader.py` (own YAML + Ossie, 314), `ossie.py` (Ossie 0.1.1 validation against a vendored JSON Schema, 55), `models.py` (query contracts, 251) and `engines/native.py` (`NativeCompiler`, 541). Confirmed on disk: those files import only stdlib, pydantic, pyyaml, jsonschema and sqlglot — no ai-parrot core — although the distribution itself depends on `ai-parrot`. The README states the compiler supports metrics, dimensions, time grains, declared one-to-many joins with fan-out rejection, filtered measures and derived metrics. FEAT-738 is the unrelated request-scoped RLS fix (TASK-4678/4679, `handlers-datasets-fixes`) that replaced FEAT-704 M12. The wiki shows no Rust/SemaFlow crate for the semantic layer: SemaFlow remains a staged later phase.

## Citations

- path: `../ai-parrot/packages/ai-parrot-semantic/pyproject.toml`
  symbol: `[project]`
  wiki: `parrot::file:packages/ai-parrot-semantic/pyproject.toml`
  excerpt: |
    license = "MIT"
    dependencies = ["ai-parrot", "sqlglot>=30.1,<31", "jsonschema>=4.20", "pyyaml>=6"]
    [project.optional-dependencies]
    duckdb = ["duckdb>=1.0"]

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 1-541
  symbol: `NativeCompiler`
  wiki: `parrot::file:packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  excerpt: |
    """Sole native SQL AST compiler; no warehouse connection or engine dispatch."""
    from sqlglot import exp
    NATIVE_AGGREGATIONS = ("sum", "count", "count_distinct", "avg", "min", "max")
    _FILTER_DIALECTS = frozenset({"duckdb", "postgres"})
    class NativeCompiler: def compile(self, query, dialect) ...

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/model.py`
  lines: 1-396
  symbol: `SemanticModel`, `Dimension`, `Metric`, `Relationship`, `validate_model_graph`
  wiki: `parrot::file:packages/ai-parrot-semantic/src/parrot/semantic/model.py`
  excerpt: |
    """Frozen, clean-room semantic graph built from public format definitions."""

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/loader.py`
  lines: 1-314
  symbol: `SemanticModelLoader`, `_lower_own_format`, `_lower_ossie`, `_ossie_metric`
  wiki: `parrot::file:packages/ai-parrot-semantic/src/parrot/semantic/loader.py` (score 0.80)
  excerpt: |
    def _lower_ossie(document): Lower the supported public Ossie subset without inferring hidden semantics.

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/ossie.py`
  lines: 1-55
  symbol: `validate_ossie_document`, `OSSIE_SPEC_VERSION`
  wiki: `parrot::file:packages/ai-parrot-semantic/src/parrot/semantic/ossie.py`
  excerpt: |
    OSSIE_SPEC_VERSION = "0.1.1"
    schema_path = files("parrot.semantic").joinpath("schemas/ossie-0.1.1.schema.json")

- path: `../ai-parrot/packages/ai-parrot-semantic/README.md`
  symbol: `ai-parrot-semantic`
  wiki: `parrot::file:packages/ai-parrot-semantic/README.md` (score 0.80)
  excerpt: |
    MIT satellite: native sqlglot compilation and ai-parrot governance.
    The current native compiler supports declared metrics, dimensions, time grains,
    declared one-to-many joins with fan-out rejection, filtered measures, and derived metrics.

- path: `../ai-parrot/sdd/tasks/index/semantic-layer.json`
  symbol: `FEAT-704`
  wiki: `parrot::file:sdd/tasks/index/semantic-layer.json`
  excerpt: |
    "feature_id": "FEAT-704", "completed_at": "2026-10-26T23:34:06+00:00", "validation_contract": "required"

- path: `../ai-parrot/sdd/specs/handlers-datasets-fixes.spec.md`
  symbol: `FEAT-738` (Request-scoped RLS injection and non-shared dataset sources)
  wiki: `parrot::file:sdd/specs/handlers-datasets-fixes.spec.md` (score 0.54)

## Notes

- Reuse options this opens: (a) depend on `ai-parrot-semantic` — not viable as-is, it pulls `ai-parrot` and the dependency would run QuerySource → ai-parrot; (b) port the MIT compile path (model/loader/ossie/native, ~1,600 lines, no core imports) into `querysource/semantic` with attribution; (c) extract it into a shared small MIT package both repos depend on. Not decided anywhere in the wiki.
- Gaps to check before a port: ai-parrot's `NativeCompiler.compile(query, dialect)` and its `SemanticQuery`/`CompiledQuery` differ from QuerySource's `compile(model, request, target)` contract; `_FILTER_DIALECTS` is only duckdb/postgres (FILTER (WHERE) vs CASE WHEN lowering); ai-parrot vendors Ossie 0.1.1 only, while FEAT-175's notes mention sidemantic's 0.1.1 / 0.2.0.dev0 profiles; sidemantic-native YAML (accepted today by QuerySource) has no equivalent — ai-parrot has its own compact YAML format.
- Latest commit on native.py seen: `0e916003e8` "TASK-4706 — join-grain safety, filtered and derived metrics".
- Wiki staleness: `wikitoolkit status` reports 89 stale sources of 2124; package facts above were re-checked on disk (file list, line counts, imports, version), the task index and FEAT-738 spec were not.
- No wiki hit for whether ai-parrot consumes `querysource[semantic]` (query returned only unrelated pages) — unconfirmed.
- [cross-lane: type=read, intent=compare ../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/models.py SemanticQuery/CompiledQuery with querysource/semantic/models.py]
- [cross-lane: type=grep, intent=does ../ai-parrot import querysource.semantic or require querysource[semantic]]
- [cross-lane: type=git_log, intent=confirm FEAT-704 rev2 merge commit/PR on ai-parrot dev and any SemaFlow/Rust work]
