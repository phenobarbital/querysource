---
id: F016
query_id: "Q028"
type: read
intent: "qsurl public doc (IR contract, limits)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-016]
---

# F016 — docs/QSURL.md: public IR contract, provider capability table, cost guards, error kinds

## Summary

308-line public doc. Fixes the IR contract ("filter root is always null, {and:[...]} or {or:[...]}"; leaf `{column, expression, value?}` + optional `dtype: date|datetime`), the `requires` order, the provider capability table (BaseProvider / sqlProvider / mysql+sqlserver / bigquery / pg / cassandra), two cost guards (`QSURL_MAX_RESIDUAL_ROWS` default 50000 and `residual_scan=False`), four error kinds (`parse, lower, unsupported, cost`, always HTTP 400 with a client-safe `detail`), and the route (`/api/v1/services/qsurl/{path:.*}`), stating the legacy `/api/v2/services/queries/{slug}` route is untouched.

## Citations

- path: `docs/QSURL.md`
  lines: 130-147
  symbol: `IR example`
  excerpt: |
      "slug": "hisense_stores",
      "fields": ["store_id", "name", "city"],
      "filter": {
        "and": [
          {"column": "state_code", "expression": "==", "value": "CA"},
          {"column": "opened", "expression": ">=", "value": "2024-01-01", "dtype": "date"}
        ]
      },
      "sort": [{"column": "name", "order": "asc"}],
      "limit": 50,
    # (excerpt = lines 133-142)

- path: `docs/QSURL.md`
  lines: 149-154
  symbol: `IR filter root / leaf contract`
  excerpt: |
    The filter root is always `null`, `{"and": [...]}` or `{"or": [...]}`; a leaf
    is `{"column", "expression", "value"?}` (`value` is absent for `is_null`/
    `not_null`), plus `"dtype": "date"|"datetime"` when the value came from an
    *unquoted* date/datetime literal (a quoted `'2024-01-01'` stays a plain
    string). `requires` lists exactly the capability tokens the query needs, in
    this fixed declaration order — **not** alphabetical:

- path: `docs/QSURL.md`
  lines: 163-171
  symbol: `Pushdown and residual evaluation`
  excerpt: |
    Each provider declares a `capabilities` set and a `residual_scan` flag
    (`querysource/providers/abstract.py`, `sql.py`, `pg.py`, `cassandra.py`).
    `querysource.qsurl.translate.split(ir, capabilities, residual_scan=...)`
    pushes every leaf whose `requires` are a subset of `capabilities` into the
    `conditions` dict the existing dialect parsers already consume (`fields`,
    `filter`, `ordering`, `_limit`, `_offset`); everything else — a root `or`, an
    unsupported operator, a second condition on an already-used column, `regex`,
    `distinct` — becomes a `ResidualPlan` applied in memory, in the fixed order
    filter → sort → project → distinct → offset → limit → rename.

- path: `docs/QSURL.md`
  lines: 173-180
  symbol: `provider capability table`
  excerpt: |
    | Provider | `capabilities` | `residual_scan` |
    |---|---|---|
    | `BaseProvider` (default; unaudited providers) | `select, filter, in_list, null_check` | `True` |
    | `sqlProvider` (Oracle, SQLite...) | base + `alias, sort, limit, offset` | `True` |
    | `mysqlProvider`, `sqlserverProvider` | base + `text_match` | `True` |
    | `bigqueryProvider` | sql + `text_match` | `True` |
    | `pgProvider` | sql + `text_match` | `True` |
    | `cassandraProvider` | `select, filter, in_list, null_check, limit` | `False` |

- path: `docs/QSURL.md`
  lines: 217-223
  symbol: `Cost guard`
  excerpt: |
    - **`QSURL_MAX_RESIDUAL_ROWS`** (`navconfig`, default `50000`): when a pushdown
      result has more rows than this before an in-memory `ResidualPlan` is
      applied, `QS._apply_residual` raises `QSUrlError(kind="cost")` **before**
      building any `DataFrame`.
    - **`residual_scan=False`**: a provider (only `cassandraProvider` today) that
      forbids a residual-only scan rejects a query whose filter cannot be pushed
      down at all, with `kind="cost"`, before any query executes:

- path: `docs/QSURL.md`
  lines: 234-239
  symbol: `error kinds`
  excerpt: |
    | `kind` | Meaning |
    |---|---|
    | `parse` | grammar error, or a pipeline-operator error (unknown op, duplicate `:top`/`:skip`) |
    | `lower` | the parse tree is syntactically valid but semantically wrong (list with a non-membership operator, a comparison with no column, an unknown result column at residual time) |
    | `unsupported` | the query needs a phase-2 capability (`functions`, `navigation`) |
    | `cost` | the [cost guard](#cost-guard) rejected the query before it ran |

- path: `docs/QSURL.md`
  lines: 294-308
  symbol: `Limits`
  excerpt: |
    - Phase-2 features are recognised by the grammar but rejected at translation
      time: `functions` (`lower(name)`, `year(opened)`, ...) and `navigation`
      (`store.region.name`) always answer `400 unsupported` today — see
      [Pushdown and residual evaluation](#pushdown-and-residual-evaluation).
    - The legacy route (`/api/v2/services/queries/{slug}`, `slug:format` suffix,
      stored-query placeholders) is untouched; qsurl is a separate, additive
      route (`/api/v1/services/qsurl/{path:.*}`).
    # (excerpt = lines 302-308)

## Notes

- Doc says qsurl compiles to an "engine-neutral JSON IR" — matches the brief's "OData as a third front-end" framing (legacy conditions + qsurl being the first two).
- "~8 KB practical URL ceiling" also bounds OData `$filter` length.
