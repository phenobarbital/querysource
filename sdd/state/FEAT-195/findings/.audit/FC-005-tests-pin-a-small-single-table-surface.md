---
id: FC-005
query_id: Q005
type: read
intent: "Which behaviours do the tests pin and which need sidemantic installed?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-005 — Tests pin a small single-table surface; no joins, no Ossie compile, no derived metrics

## Summary

Every model used by the tests is `format: sidemantic` with one or two independent single-table models, `agg: sum|count` metrics (`sql: amount`), `categorical` and `time` dimensions. Pinned behaviours: 501 without the package, unknown compiler name, no DuckDB connection, bare-name qualification and ambiguity errors, `time_grain` rewrite and explicit `__grain` precedence, limit capping with warning, `security: {access: true}` denied without `user_attributes` (403) and allowed with `{}`, catalog kinds/granularities, structured `in` filter reaching SQL as real columns with quoted literals, rejection of free-form `order_by`, and (integration, opt-in) role row filters on PostgreSQL. Nothing tests joins/relationships, Ossie documents through the compiler, ratio/derived metrics, or any dialect other than `postgres`. SQL assertions are substring checks (`"SUM("`, `"LIMIT 100"`, `"ORDER BY"`), not golden strings.

## Citations

- path: `tests/semantic/test_sidemantic_compiler.py`
  lines: 17-61
  symbol: `MODEL_YAML`
  excerpt: |
    models:
      - name: orders
        table: orders
        metrics:
          - {name: revenue, agg: sum, sql: amount}
        dimensions:
          - {name: order_date, type: time, granularity: day}
    SECURED_YAML: security: {access: true}

- path: `tests/semantic/test_sidemantic_compiler.py`
  lines: 110-127
  symbol: `test_compile_only_adapter_never_executes`
  excerpt: |
    monkeypatch.setattr(duckdb, "connect", boom)
    assert "SUM(" in result.sql

- path: `tests/semantic/test_sidemantic_compiler.py`
  lines: 144-176
  symbol: `test_compiler_time_grain_rewrite`
  excerpt: |
    assert result.dimensions == ["orders.order_date__month"]
    assert explicit.dimensions == ["orders.order_date__day"]
    ...
    compiler.compile(ref, SemanticQuery(metrics=["revenue"]), _target(user_attributes=None))  # -> 403

- path: `tests/semantic/test_sidemantic_compiler.py`
  lines: 186-212
  symbol: `test_compiler_filters_reach_sql_as_real_columns`
  excerpt: |
    assert '"orders.region"' not in result.sql
    assert "'ES'" in result.sql and "'PT'" in result.sql

- path: `tests/integration/test_semantic_postgres.py`
  lines: 75-106
  symbol: `test_semantic_slug_end_to_end_postgres`
  excerpt: |
    sql, error = await QS(slug=SLUG, conditions=conditions, principal=_analyst()).dry_run()
    assert "DATE_TRUNC" not in sql.upper()
    assert regions == {"ES", "PT"}
    fields = {field.name: field for field in get_compiler("sidemantic").catalog(model, target)}

- path: `tests/semantic/conftest.py`
  lines: 14-40
  symbol: `INLINE_RESOURCE_YAML`
  excerpt: |
    semantic:
      format: sidemantic
      definition:
        models: [...]
    governance:
      row_filters: {default: [], analyst: [{field: region, op: in, value: ["ES", "PT"]}]}

## Notes

- Because assertions are substring-level, a native compiler can satisfy the existing suite without byte-parity with sidemantic's SQL; ai-parrot replaced its sidemantic parity tests with per-dialect golden SQL (FC-009).
- The AMBIGUOUS_YAML fixture has two models in one document with no relationship: only single-model selection is exercised.
