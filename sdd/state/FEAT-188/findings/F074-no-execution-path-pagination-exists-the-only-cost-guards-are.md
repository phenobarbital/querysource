---
id: F074
query_id: "Q010"
type: wiki_query
intent: "Row limits / cost guards / pagination on query execution (brief §5.8)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FW-010]
---

# F074 — No execution-path pagination exists; the only cost guards are the qsurl residual limits

## Summary

The query surfaced FEAT-090 (sdd/specs/querysource-slug-list-pagination.spec.md), which paginates only the management LIST endpoint (`GET /api/v1/management/queries`: `page`/`page_size` default 50 max 200, `X-Total-Count`/`X-Page`/`X-Page-Size` headers) and names "Pagination for the MultiQuery, QueryExecutor, or QueryService endpoints" as an explicit Non-Goal. Nothing in the wiki shows server-driven paging (next link, cursor, total count) on slug execution. A follow-up query found the cost guards that do exist, both from qsurl (docs/QSURL.md "Cost guard"): `QSURL_MAX_RESIDUAL_ROWS` (navconfig, default 50000) makes `QS._apply_residual` raise `QSUrlError(kind="cost")` before any DataFrame is built when a pushdown result exceeds it and a residual plan must run; and a provider with `residual_scan=False` (only `cassandraProvider` today) rejects a filter that cannot be pushed down at all. Client-driven `limit`/`offset` exist as IR pipeline operators (`:top/:limit`, `:skip/:offset`) lowered to `_limit`/`_offset` conditions. So `@odata.nextLink`, a server max page size and `$count` are all new work, and brief §5.8 ("reject full scans from non-pushable filters") is already covered only for the residual stage.

## Citations

- path: `sdd/specs/querysource-slug-list-pagination.spec.md`
  wiki_page_id: `querysource::file:sdd/specs/querysource-slug-list-pagination.spec.md`
  score: 1
  excerpt: |
    ### Non-Goals (explicitly out of scope)
    - Pagination for the `MultiQuery`, `QueryExecutor`, or `QueryService` endpoints.
    - Cursor/keyset pagination — offset pagination is sufficient at this scale.

- path: `docs/QSURL.md`
  wiki_page_id: `querysource::file:docs/QSURL.md`
  score: 0.33
  excerpt: |
    - **`QSURL_MAX_RESIDUAL_ROWS`** (`navconfig`, default `50000`): when a pushdown
      result has more rows than this before an in-memory `ResidualPlan` is
      applied, `QS._apply_residual` raises `QSUrlError(kind="cost")` **before**
      building any `DataFrame`.
    - **`residual_scan=False`**: a provider (only `cassandraProvider` today) that
      forbids a residual-only scan rejects a query whose filter cannot be pushed
      down at all, with `kind="cost"`, before any query executes

- path: `sdd/specs/qsurl-parser.spec.md`
  wiki_page_id: `querysource::file:sdd/specs/qsurl-parser.spec.md`
  score: 0.09
  excerpt: |
    - **G12 — Cost guard**: residual work is bounded by `QSURL_MAX_RESIDUAL_ROWS`
      and the provider `residual_scan` flag.

- path: `tests/qsurl/test_qs_residual.py`
  symbol: `test_cost_guard`
  wiki_page_id: `querysource::sym:tests/qsurl/test_qs_residual.py#test_cost_guard`
  score: 0.55
  excerpt: |
    (test of the QSURL_MAX_RESIDUAL_ROWS guard)

- path: `tests/e2e/test_qsurl_dry_run.py`
  symbol: `test_cassandra_residual_only_is_cost`
  wiki_page_id: `querysource::sym:tests/e2e/test_qsurl_dry_run.py#test_cassandra_residual_only_is_cost`
  score: 1
  excerpt: |
    (e2e test: residual-only filter on cassandra → kind="cost")

- path: `sdd/tasks/completed/TASK-624-pagination-models-and-sql-builders.md`
  wiki_page_id: `querysource::file:sdd/tasks/completed/TASK-624-pagination-models-and-sql-builders.md`
  score: 0.56
  excerpt: |
    TASK-624: Pagination Models and SQL Builders (management list only; reused by the describe list via handlers/_pagination.py)

- path: `tests/handlers/test_querymanager_pagination.py`
  wiki_page_id: `querysource::file:tests/handlers/test_querymanager_pagination.py`
  score: 0.64
  excerpt: |
    Unit + integration tests for the FEAT-090 slug list pagination feature.

## Notes

- No evidence in the wiki of a global max-rows cap on `QS`/`QueryService` execution, nor of `querylimit` handling on the HTTP path (the term appears only in the parrot-querysource MCP tool descriptions, not in pages returned here). Treat "no server-side row cap" as unverified, not proven.
- Offset paging over a stored query without a stable `ORDER BY` gives non-deterministic pages; OData `$skiptoken`/nextLink design needs a decision on ordering, and slugs have no declared key.
- A second cost axis is unguarded: a pushdown result under 50000 rows is fine, but a query with NO residual plan has no row bound at all per the doc.
- [cross-lane: type=grep, intent=querylimit|_limit|max_rows|QSURL_MAX_RESIDUAL_ROWS in querysource/ to locate any global row cap and where _limit/_offset are rendered per parser]
- [cross-lane: type=read, intent=querysource/queries/qs.py _apply_residual — order of limit/offset vs residual filter]

[citation-check: stale] tests/qsurl/test_qs_residual.py — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] sdd/tasks/completed/TASK-624-pagination-models-and-sql-builders.md — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
