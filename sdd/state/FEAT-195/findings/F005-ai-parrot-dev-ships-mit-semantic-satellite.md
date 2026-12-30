---
id: F005
query_id: Q007
type: tree
intent: "What semantic-layer code exists on ai-parrot dev today?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-007, FC-008, FG-002, FW-003]
---

# F005 — ai-parrot `dev` ships a complete MIT satellite `ai-parrot-semantic` (≈9.6k lines) with the native compiler already in place

## Summary

On the checked-out `dev` of `../ai-parrot`, `packages/ai-parrot-semantic/` exists with 43 Python source modules (≈9,626 lines) and ≈60 test modules. The native sqlglot compiler **is on dev** (`engines/native.py`, 541 lines), next to a typed model graph (`model.py`), loader with Ossie lowering (`loader.py`), vendored Ossie 0.1.1 JSON Schema (`schemas/ossie-0.1.1.schema.json`), governance (`governance/{pbac,rls,masking,guard,lineage,pipeline}.py`), policy, audit, cache, catalog, execution, toolkit and an `accounting/` sub-package. The package is declared `license = "MIT"` and depends on `ai-parrot`, `sqlglot>=30.1,<31`, `jsonschema>=4.20`, `pyyaml>=6`; no sidemantic anywhere.

`NativeCompiler(LoadedModel).compile(query, dialect)` builds `exp.select(...)` directly (no SQL strings): projections with aliases, GROUP BY (or DISTINCT without metrics), declared one-to-many joins with a BFS plan and fan-out rejection, WHERE vs HAVING by filter target, typed literals, `DATE_TRUNC` grains, limit clamped to policy limits, then `select.sql(dialect=dialect)`. Aggregations: `sum, count, count_distinct, avg, min, max`; filtered measures as `FILTER (WHERE …)` on duckdb/postgres and `CASE WHEN` elsewhere; derived metrics parsed with Python `ast` (arithmetic only). The model is a frozen pydantic graph (`SemanticModel`/`Dimension`/`Metric`/`Relationship`) in an **own YAML format that is not sidemantic's** (`kind`/`column`/`grain`, mandatory `columns` and `primary_key`). Ossie 0.1.1 is validated against a vendored schema and lowered for a narrow subset (single dataset, simple ANSI_SQL columns, no relationships). The compile path (`engines/native.py`, `model.py`, `models.py`, `errors.py`, `ossie.py`, `cache.py`) imports only stdlib, pydantic, sqlglot, jsonschema; `loader.py` imports `policy.py`, which imports `parrot.auth.RlsRule` — that is the single hook into ai-parrot core, and every model requires a `<name>.policy.yaml` side-file.

On ai-parrot's local `dev` (3 sdd-only commits ahead of `origin/dev`, none touching the semantic package) `packages/ai-parrot-semantic` is landed and released (v2.2.0 2026-12-02 … v3.1.3 2026-12-23). It contains `engines/native.py` ("Sole native SQL AST compiler", 541 lines, `class NativeCompiler`), `ossie.py`, `loader.py`, a `governance/` package (pbac, rls, masking, guard, lineage, pipeline) and a vendored `schemas/ossie-0.1.1.schema.json`. Its `pyproject.toml` declares `license = "MIT"` and depends on `ai-parrot`, `sqlglot>=30.1,<31`, `jsonschema>=4.20`, `pyyaml>=6` — no sidemantic. The FEAT-704 task index shows 26/26 tasks done (spec revision 0.4, completed 2026-10-26). Later work built on it: FEAT-713 accounting metrics (2026-11-12), FEAT-769 example, FEAT-880 DatasetManager source, FEAT-1049 semantic data access (2026-12-19/20).

On ai-parrot `dev` the satellite `packages/ai-parrot-semantic` exists (version 3.1.3, `license = "MIT"`) and the FEAT-704 task index is closed (`completed_at` 2026-10-26, tasks `done`/`verified`). The compile path is `model.py` (frozen Pydantic graph, 396 lines), `loader.py` (own YAML + Ossie, 314), `ossie.py` (Ossie 0.1.1 validation against a vendored JSON Schema, 55), `models.py` (query contracts, 251) and `engines/native.py` (`NativeCompiler`, 541). Confirmed on disk: those files import only stdlib, pydantic, pyyaml, jsonschema and sqlglot — no ai-parrot core — although the distribution itself depends on `ai-parrot`. The README states the compiler supports metrics, dimensions, time grains, declared one-to-many joins with fan-out rejection, filtered measures and derived metrics. FEAT-738 is the unrelated request-scoped RLS fix (TASK-4678/4679, `handlers-datasets-fixes`) that replaced FEAT-704 M12. The wiki shows no Rust/SemaFlow crate for the semantic layer: SemaFlow remains a staged later phase.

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

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 1-27
  symbol: module header
  excerpt: |
    """Sole native SQL AST compiler; no warehouse connection or engine dispatch."""
    from sqlglot import exp
    from ..loader import LoadedModel
    from ..model import Metric, Relationship, SemanticModel
    NATIVE_AGGREGATIONS = ("sum", "count", "count_distinct", "avg", "min", "max")
    _FILTER_DIALECTS = frozenset({"duckdb", "postgres"})

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 72-157
  symbol: `NativeCompiler.compile`
  excerpt: |
    plan = self._plan(query)
    select = exp.select(*projections).from_(self._table_expr(plan.base, plan))
    for _parent, child, relationship in plan.joins:
        select = select.join(..., on=self._join_condition(relationship, plan), join_type=relationship.join_type)
    if query.metrics and groups: select.set("group", exp.Group(expressions=groups))
    elif not query.metrics:      select.set("distinct", exp.Distinct())
    ...
    return CompiledQuery(sql=select.sql(dialect=dialect), dialect=dialect, members=..., tables=..., cache_key=...)

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 387-412
  symbol: `NativeCompiler._metric_expr`
  excerpt: |
    if predicate is not None and dialect not in _FILTER_DIALECTS:
        column = exp.Case(ifs=[exp.If(this=predicate, true=argument)])
    ...
    return exp.Filter(this=aggregate, expression=exp.Where(this=predicate))

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 488-541
  symbol: `NativeCompiler._filter_leaf`
  excerpt: |
    if leaf.op == "equals": return exp.EQ(this=column, expression=values[0])
    if leaf.op == "contains": ... exp.Escape(this=like, expression=exp.Literal.string("\\"))
    def _grain_expr(self, column, grain): return exp.DateTrunc(this=column, unit=exp.Var(this=grain.upper()))

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/__init__.py`
  lines: 29-46
  symbol: `compile`
  excerpt: |
    compiled = await asyncio.to_thread(NativeCompiler(model).compile, query, dialect)

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/model.py`
  lines: 64-150
  symbol: `SemanticModel`
  excerpt: |
    class Dimension(BaseModel, frozen=True):  # name, kind: categorical|numeric|time, column, grain
    class Metric(BaseModel, frozen=True):     # name, agg, column, sql (derived), filter
    class Relationship(BaseModel, frozen=True):  # from_model, to_model, cardinality: one_to_many, from_columns, to_columns, join_type
    class SemanticModel(BaseModel, frozen=True): # name, table, columns, primary_key, dimensions, metrics, relationships

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/loader.py`
  lines: 163-250
  symbol: `SemanticModelLoader._models_from_documents`
  excerpt: |
    lowered = _lower_ossie(document) if is_ossie_document(document) else _lower_own_format(document)
    def _lower_own_format(document):  # requires exactly {"models": [...]}
    def _lower_ossie(document):
        validate_ossie_document(document)
        if len(datasets) != 1: raise SemanticPolicyError("unsupported_ossie", ...)
        if semantic_model.get("relationships"): raise SemanticPolicyError("unsupported_ossie", ...

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/loader.py`
  lines: 126-134
  symbol: `SemanticModelLoader._build_snapshot`
  excerpt: |
    policy_path = self.models_dir / f"{name}.policy.yaml"
    if not policy_path.is_file():
        raise SemanticPolicyError("missing_policy", "Each semantic model requires a policy side-file", ...)

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/ossie.py`
  lines: 14-55
  symbol: `validate_ossie_document`
  excerpt: |
    OSSIE_SPEC_VERSION = "0.1.1"
    schema_path = files("parrot.semantic").joinpath("schemas/ossie-0.1.1.schema.json")
    validator = jsonschema.Draft202012Validator(_schema())

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/policy.py`
  lines: 12-19
  symbol: imports
  excerpt: |
    import sqlglot
    from parrot.auth import RlsRule
    from .models import Limits, ModelMember, SemanticQuery

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/models.py`
  lines: 102-116
  symbol: `SemanticQuery`
  excerpt: |
    model: str; metrics; dimensions; time_dimensions: list[TimeDimension]
    filters: FilterGroup | None   # typed tree: op and/or, FilterLeaf(member, op, values)
    order_by: list[OrderBy]; limit; offset; timezone; saved_query

- path: `../ai-parrot/packages/ai-parrot-semantic/tests/fixtures/models/orders.yml`
  lines: 1-22
  symbol: fixture
  excerpt: |
    - name: orders
      table: sales.orders
      columns: {id: INTEGER, customer_id: INTEGER, region: VARCHAR, ...}
      primary_key: [id]
      dimensions: [{name: order_date, kind: time, column: order_date, grain: month}]
      metrics: [{name: revenue, agg: sum, column: amount}]

- path: `../ai-parrot/packages/ai-parrot-semantic/pyproject.toml`
  lines: 6-15
  excerpt: |
    name = "ai-parrot-semantic"
    license = "MIT"
    dependencies = ["ai-parrot", "sqlglot>=30.1,<31", "jsonschema>=4.20", "pyyaml>=6"]
    duckdb = ["duckdb>=1.0"]

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 1-20
  symbol: `NativeCompiler`
  excerpt: |
    """Sole native SQL AST compiler; no warehouse connection or engine dispatch."""
    from sqlglot import exp
    from ..loader import LoadedModel
    from ..model import Metric, Relationship, SemanticModel
    from ..models import CompiledQuery, FilterGroup, FilterLeaf, Grain, SemanticQuery
    NATIVE_AGGREGATIONS = ("sum", "count", "count_distinct", "avg", "min", "max")
    _FILTER_DIALECTS = frozenset({"duckdb", "postgres"})

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/ossie.py` (55 lines), `loader.py`, `governance/rls.py`, `governance/pbac.py`, `schemas/ossie-0.1.1.schema.json` — present on dev (tree listing)

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 1-15
  excerpt: |
    id: FEAT-704
    revision: 2
    title: "Semantic layer rev2 — native sqlglot compiler as the only engine, sidemantic (AGPL-3.0) removed, SemaFlow (MIT) staged for the Rust phase, BSL reserved for joins"
    status: review
    fetched_at: 2026-10-25

- path: `../ai-parrot/sdd/tasks/index/semantic-layer.json`
  excerpt: |
    feature_id FEAT-704, spec_revision 0.4, created_at 2026-10-19, completed_at 2026-10-26T23:34:06, 26 tasks, all status done
- branches (ai-parrot):
  - `origin/feat-FEAT-704-semantic-layer` — 2026-10-27 — `93e84914db` sdd: FEAT-704 — leave ledger events.jsonl identical to dev
  - `origin/fix-feat-704-ci-registration` — 2026-10-27 — `b51b372ac3` register ai-parrot-semantic in CI
  - `origin/fix-semantic-packaging-test` — 2026-10-28 — `07adb66f01`
  - `origin/ci/release-semantic` — 2026-10-29 — `27c86d1f53` ci(release): build and publish ai-parrot-semantic
  - `origin/feat-FEAT-769-semantic-layer-example` — 2026-10-30 — `8383b43dc9`
  - `origin/feat-FEAT-880-datasetmanager-semantic-source` — 2026-11-12 — `3260e17911`
  - `origin/feat-FEAT-1049-semantic-data-access-integration` — 2026-12-20 — `c7103d2195` (plus 24 local per-task sub-branches dated 2026-12-19)
  - `origin/feat-FEAT-738-handlers-datasets-fixes` — 2026-10-24 — `34e818d8f8` (NOT a semantic branch)
- commits on dev touching `packages/ai-parrot-semantic` (newest first): `d7c4dcc3c2` 2026-12-23 release v3.1.3 · `94465b06fb` 2026-12-20 release v3.1.0 · `e4d6122ba8` 2026-12-20 FEAT-1063 TASK-6690 · `4dd651cb04` 2026-12-19 TASK-6610 verify credential targets and final SQL at dispatch · `40c982cca3` 2026-12-19 TASK-6609 authorize governed plans · `504ee4414c` 2026-12-11 release v3.0.0 · `8541220e53` 2026-12-07 release v2.3.0 · `f9f6709983` 2026-12-02 release v2.2.0 · `8e2c881562` 2026-11-12 FEAT-713 accounting metrics docs

- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/loader.py`
  lines: 1-314
  symbol: `SemanticModelLoader`, `_lower_own_format`, `_lower_ossie`, `_ossie_metric`
  wiki: `parrot::file:packages/ai-parrot-semantic/src/parrot/semantic/loader.py` (score 0.80)
  excerpt: |
    def _lower_ossie(document): Lower the supported public Ossie subset without inferring hidden semantics.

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

- Tests present for the pieces of interest: `tests/test_native_compiler.py`, `test_native_extensions.py`, `test_model_graph.py`, `test_loader.py`, `test_ossie.py`, `test_rls_pushdown.py`.
- `[cross-lane: type=git_log, intent=confirm merge commit/PR and date that landed packages/ai-parrot-semantic on ai-parrot dev]`

- Contract gaps versus QuerySource's request model: ai-parrot's `SemanticQuery` has a mandatory `model`, typed `time_dimensions`, a typed filter tree with different operator names (`equals`, `not_equals`, `contains`, `is_set`, …, no `like`/`ilike`, no SQL-string filters) and typed `OrderBy`. QuerySource's has bare-name qualification, `time_grain`, `__grain` suffixes, SQL-string filters and `"field desc"` strings (F001). An adapter or a port must translate.
- No `security:`/Jinja equivalent in the ai-parrot model; access control there is PBAC + policy side-file + RLS push-down on the compiled AST (`governance/rls.py`, not read in this lane).
- The grain expression is always `DATE_TRUNC`; dialect transpilation is left to sqlglot. ai-parrot's golden tests cover postgres, bigquery and duckdb only (F006); QuerySource documents mysql, tsql, oracle and sqlite too (F004).
- Metric `sql` in ai-parrot means *derived expression over metrics*; in sidemantic-native YAML `sql` is the *column/expression being aggregated* (`{agg: sum, sql: amount}`). The same key with different meaning is a migration trap.

- **FEAT-738 in ai-parrot is `handlers-datasets-fixes`, not a semantic feature.** The source text and the wiki memory say "FEAT-704 M12 is superseded by FEAT-738"; that is consistent with a dataset-handler follow-up, not with "FEAT-738 = native compiler". The native compiler is FEAT-704 itself (rev2 / spec 0.4).
- The native compiler has **landed**: `engines/native.py` is on dev and published; there is no open branch still carrying it.
- The native engine's filter dialect set is only `duckdb` and `postgres`, and aggregations are sum/count/count_distinct/avg/min/max — narrower than what sidemantic offers; coverage versus QuerySource's dialect registry needs checking.
- The package hard-depends on `ai-parrot`, so QuerySource cannot simply add it as a dependency without pulling ai-parrot in; reuse would mean porting the MIT code or extracting it.
- Git budget ran out (10/10) before isolating the exact commits that created the rev2 proposal and `engines/native.py`; dates above come from the proposal frontmatter (2026-10-25) and the task index (completed 2026-10-26), not from `git log` on those two files.
- [cross-lane: type=read, intent=read ../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py, ossie.py, loader.py and governance/rls.py in full to judge portability into querysource/semantic/compilers]
- [cross-lane: type=grep, intent=which dialects does querysource/semantic/dialects.py register versus the native engine's duckdb/postgres filter dialects]
- [cross-lane: type=grep, intent=does ai-parrot depend on querysource or the reverse (dependency direction decides whether a shared package is possible)]

- Reuse options this opens: (a) depend on `ai-parrot-semantic` — not viable as-is, it pulls `ai-parrot` and the dependency would run QuerySource → ai-parrot; (b) port the MIT compile path (model/loader/ossie/native, ~1,600 lines, no core imports) into `querysource/semantic` with attribution; (c) extract it into a shared small MIT package both repos depend on. Not decided anywhere in the wiki.
- Gaps to check before a port: ai-parrot's `NativeCompiler.compile(query, dialect)` and its `SemanticQuery`/`CompiledQuery` differ from QuerySource's `compile(model, request, target)` contract; `_FILTER_DIALECTS` is only duckdb/postgres (FILTER (WHERE) vs CASE WHEN lowering); ai-parrot vendors Ossie 0.1.1 only, while FEAT-175's notes mention sidemantic's 0.1.1 / 0.2.0.dev0 profiles; sidemantic-native YAML (accepted today by QuerySource) has no equivalent — ai-parrot has its own compact YAML format.
- Latest commit on native.py seen: `0e916003e8` "TASK-4706 — join-grain safety, filtered and derived metrics".
- Wiki staleness: `wikitoolkit status` reports 89 stale sources of 2124; package facts above were re-checked on disk (file list, line counts, imports, version), the task index and FEAT-738 spec were not.
- No wiki hit for whether ai-parrot consumes `querysource[semantic]` (query returned only unrelated pages) — unconfirmed.
- [cross-lane: type=read, intent=compare ../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/models.py SemanticQuery/CompiledQuery with querysource/semantic/models.py]
- [cross-lane: type=grep, intent=does ../ai-parrot import querysource.semantic or require querysource[semantic]]
- [cross-lane: type=git_log, intent=confirm FEAT-704 rev2 merge commit/PR on ai-parrot dev and any SemaFlow/Rust work]
