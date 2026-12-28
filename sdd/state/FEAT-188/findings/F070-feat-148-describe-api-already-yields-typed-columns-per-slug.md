---
id: F070
query_id: "Q006"
type: wiki_query
intent: "Per-slug column/type metadata: describe API and dataset info (brief §5.3)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FW-006]
---

# F070 — FEAT-148 describe API already yields typed columns per slug via prepare-never-execute

## Summary

Per-slug schema exists: `QueryDescribe.columns` (querysource/handlers/describe.py L299-359, `GET /api/v1/queries/{slug}/columns`, FEAT-148) returns `ColumnsResponse{slug, columns:[{name,type}], columns_source: "prepare"|"declared"|"unavailable", warnings}`. It builds a `QS`, calls `provider.describe_columns()` under `QS_DESCRIBE_COLUMNS_TIMEOUT`, and never executes the query. Typed columns come only from providers that override the hook: `pgProvider.describe_columns` (querysource/providers/pg.py L64-89) prepares the statement and returns `a.type.name` (PostgreSQL type names); `semanticProvider.describe_columns` (L182-198) uses the compiler catalog; the `BaseProvider` default (querysource/providers/abstract.py L307-330) returns names with `type: None`. When the rendered query still has unresolved non-reserved placeholders the prepare is skipped (`prepare_skipped` warning) and the endpoint falls back to `attributes.columns` with `type: None` ("declared"). So for `$metadata`: PG slugs can be typed for free, every other driver and every slug with mandatory placeholders yields untyped or no columns — CSDL needs a fallback (declared types on the slug, or a limit-0 probe) for those.

## Citations

- path: `querysource/handlers/describe.py`
  lines: 299-359
  symbol: `QueryDescribe.columns`
  wiki_page_id: `querysource::sym:querysource/handlers/describe.py#QueryDescribe.columns`
  score: 0.32
  excerpt: |
    await asyncio.wait_for(qs.build_provider(), QS_DESCRIBE_COLUMNS_TIMEOUT)
    provider = qs.get_source()
    query_str = str(provider.get_query() or "")
    names, _ = extract_placeholders(query_str)
    unresolved = [n for n in (names or []) if n not in RESERVED_PLACEHOLDERS]
    if unresolved:
        warnings.append(f"prepare_skipped: unresolved placeholders {sorted(unresolved)}")
    else:
        cols = await asyncio.wait_for(provider.describe_columns(), QS_DESCRIBE_COLUMNS_TIMEOUT)

- path: `querysource/handlers/describe.py`
  lines: 72-78
  symbol: `ColumnsResponse`
  wiki_page_id: `querysource::sym:querysource/handlers/describe.py#ColumnsResponse`
  excerpt: |
    slug: str
    columns: list[ColumnInfo]
    columns_source: Literal["prepare", "declared", "unavailable"]
    warnings: list[str] = []

- path: `querysource/providers/pg.py`
  lines: 64-89
  symbol: `pgProvider.describe_columns`
  wiki_page_id: `querysource::sym:querysource/providers/pg.py#pgProvider.describe_columns`
  score: 0.13
  excerpt: |
    async with await self._connection.connection() as conn:
        stmt, _ = await conn.prepare(self._query)
        return [
            {"name": a.name, "type": getattr(getattr(a, "type", None), "name", None)}
            for a in stmt.get_attributes()
        ]

- path: `querysource/providers/abstract.py`
  lines: 307-330
  symbol: `BaseProvider.describe_columns`
  wiki_page_id: `querysource::sym:querysource/providers/abstract.py#BaseProvider.describe_columns`
  excerpt: |
    """Return output columns as ``[{'name': str, 'type': Optional[str]}]``.
    Default: untyped names derived from :meth:`columns`. Never executes the query.
    Returns ``[]`` when column discovery is unsupported or yields nothing."""

- path: `querysource/providers/semantic.py`
  lines: 182-198
  symbol: `semanticProvider.describe_columns`
  wiki_page_id: `querysource::sym:querysource/providers/semantic.py#semanticProvider.describe_columns`
  excerpt: |
    Return output aliases paired with types from the compiler catalog.

- path: `tests/handlers/test_describe_columns.py`
  symbol: `test_columns_prepare_typed`
  wiki_page_id: `querysource::file:tests/handlers/test_describe_columns.py`
  score: 1
  excerpt: |
    assert resp_data["columns_source"] == "prepare"
    assert resp_data["columns"] == [{"name": "id", "type": "integer"}, {"name": "name", "type": "string"}]

- path: `sdd/tasks/completed/TASK-738-provider-describe-columns.md`
  wiki_page_id: `querysource::file:sdd/tasks/completed/TASK-738-provider-describe-columns.md`
  score: 0.82
  excerpt: |
    TASK-738: Typed columns provider hook (`describe_columns`)

- path: `sdd/tasks/completed/TASK-741-describe-handler-columns-vocabulary.md`
  wiki_page_id: `querysource::file:sdd/tasks/completed/TASK-741-describe-handler-columns-vocabulary.md`
  score: 0.1
  excerpt: |
    TASK-741: Describe handler — columns and vocabulary endpoints

- path: `sdd/tasks/completed/TASK-743-describe-tenant-routes.md`
  wiki_page_id: `querysource::file:sdd/tasks/completed/TASK-743-describe-tenant-routes.md`
  score: 0.38
  excerpt: |
    TASK-743: Per-tenant describe routes (blocked on FEAT-147)

- path: `sdd/tasks/index/describe-queryslug.json`
  wiki_page_id: `querysource::file:sdd/tasks/index/describe-queryslug.json`
  score: 0.83
  excerpt: |
    (task index of FEAT-148 describe-queryslug)

## Notes

- The describe list endpoint (`QueryDescribe.describe_list`, L156-283, `GET .../queries/describe`) is paginated, pre-filtered by program and then PBAC-filtered — it is the natural source for the OData service document (see FW-009).
- Error behaviour worth preserving: datasource down → 200 with `columns_source: "unavailable"` (never 500), slug vanished → body-less 404.
- `DescribeWriter` (pandas `describe()` statistics, optional Great Expectations) is unrelated to schema metadata and is commented out of `WRITERS`.
- No per-column nullability or key information is exposed anywhere the wiki surfaced; CSDL `Key` must be decided separately.
- [cross-lane: type=read, intent=sdd/specs for FEAT-148 (describe-queryslug) and sdd/tasks/completed/TASK-738: the type vocabulary returned by describe_columns per driver]
- [cross-lane: type=grep, intent=which providers override describe_columns or columns() besides pg and semantic]

[citation-check: stale] sdd/tasks/index/describe-queryslug.json — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
