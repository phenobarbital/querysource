---
id: FC-008
query_id: Q008
type: read
intent: "How does ai-parrot's native sqlglot compiler work, and can QuerySource reuse or port it?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-008 — ai-parrot's `NativeCompiler` builds a sqlglot AST from a frozen typed graph; its compile core imports nothing from ai-parrot except via `policy.py`

## Summary

`NativeCompiler(LoadedModel).compile(query, dialect)` builds `exp.select(...)` directly (no SQL strings): projections with aliases, GROUP BY (or DISTINCT without metrics), declared one-to-many joins with a BFS plan and fan-out rejection, WHERE vs HAVING by filter target, typed literals, `DATE_TRUNC` grains, limit clamped to policy limits, then `select.sql(dialect=dialect)`. Aggregations: `sum, count, count_distinct, avg, min, max`; filtered measures as `FILTER (WHERE …)` on duckdb/postgres and `CASE WHEN` elsewhere; derived metrics parsed with Python `ast` (arithmetic only). The model is a frozen pydantic graph (`SemanticModel`/`Dimension`/`Metric`/`Relationship`) in an **own YAML format that is not sidemantic's** (`kind`/`column`/`grain`, mandatory `columns` and `primary_key`). Ossie 0.1.1 is validated against a vendored schema and lowered for a narrow subset (single dataset, simple ANSI_SQL columns, no relationships). The compile path (`engines/native.py`, `model.py`, `models.py`, `errors.py`, `ossie.py`, `cache.py`) imports only stdlib, pydantic, sqlglot, jsonschema; `loader.py` imports `policy.py`, which imports `parrot.auth.RlsRule` — that is the single hook into ai-parrot core, and every model requires a `<name>.policy.yaml` side-file.

## Citations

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

## Notes

- Contract gaps versus QuerySource's request model: ai-parrot's `SemanticQuery` has a mandatory `model`, typed `time_dimensions`, a typed filter tree with different operator names (`equals`, `not_equals`, `contains`, `is_set`, …, no `like`/`ilike`, no SQL-string filters) and typed `OrderBy`. QuerySource's has bare-name qualification, `time_grain`, `__grain` suffixes, SQL-string filters and `"field desc"` strings (FC-002). An adapter or a port must translate.
- No `security:`/Jinja equivalent in the ai-parrot model; access control there is PBAC + policy side-file + RLS push-down on the compiled AST (`governance/rls.py`, not read in this lane).
- The grain expression is always `DATE_TRUNC`; dialect transpilation is left to sqlglot. ai-parrot's golden tests cover postgres, bigquery and duckdb only (FC-009); QuerySource documents mysql, tsql, oracle and sqlite too (FC-006).
- Metric `sql` in ai-parrot means *derived expression over metrics*; in sidemantic-native YAML `sql` is the *column/expression being aggregated* (`{agg: sum, sql: amount}`). The same key with different meaning is a migration trap.
