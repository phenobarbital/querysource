---
id: F029
query_id: "Q046"
type: read
intent: "Shared pagination helper for handlers."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-029]
---

# F029 — _pagination.py paginates slug LISTINGS (page/page_size + SQL builders), not query results

## Summary

`querysource/handlers/_pagination.py` (493 lines; L1-130 and L186-215 read, rest from the wiki outline) serves the slug management/describe list endpoints: `PaginationParams` (Pydantic: `page >= 1`, `page_size` 1..200 default 50, `sort_field` allowlisted, `sort_direction`, `search`, `fields`), `PaginationMeta`/`PaginatedResponse` (`{data, meta:{page, page_size, total, total_pages}}`) and safe SQL builders over the definitions table (`build_where_clause`, `build_order_by`, `build_count_sql`, `compose_where`, `build_scan_sql`, `build_page_sql`, identifier allowlisting). It is page-number based with `X-Total-Count`/`X-Page` headers, and has no cursor/continuation-token or `nextLink` concept.

## Citations

- path: `querysource/handlers/_pagination.py`
  lines: 39-42
  symbol: `DEFAULT_PAGE_SIZE / MAX_PAGE_SIZE / defaults`
  excerpt: |
    DEFAULT_PAGE_SIZE: int = 50
    MAX_PAGE_SIZE: int = 200
    DEFAULT_SORT_FIELD: str = "updated_at"
    DEFAULT_SORT_DIRECTION: SortDirection = "desc"

- path: `querysource/handlers/_pagination.py`
  lines: 44-47
  symbol: `FILTERABLE_COLUMNS`
  excerpt: |
    # Columns allowlisted for WHERE / filter kwargs — every key of the live
    # ``QueryModel.columns()`` dict. Frozen so the set is hashable and immutable.
    _MODEL_COLUMNS: dict = QueryModel.columns(QueryModel)
    FILTERABLE_COLUMNS: frozenset[str] = frozenset(_MODEL_COLUMNS.keys())

- path: `querysource/handlers/_pagination.py`
  lines: 79-98
  symbol: `PaginationParams`
  excerpt: |
        page: int = Field(default=1, ge=1)
        page_size: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)
        sort_field: str = Field(default=DEFAULT_SORT_FIELD)
        sort_direction: SortDirection = Field(default=DEFAULT_SORT_DIRECTION)
        search: str | None = Field(default=None, max_length=255)
        fields: list[str] | None = Field(default=None)
    # (excerpt = lines 93-98)

- path: `querysource/handlers/describe.py`
  lines: 253-264
  symbol: `QueryDescribe.describe_list (pagination headers)`
  excerpt: |
            total = len(visible)
            total_pages = ceil(total / params.page_size) if total else 0
            page_rows = visible[params.offset: params.offset + params.page_size]
            
            # Build headers
            headers = {
                "X-Total-Count": str(total),
                "X-Page": str(params.page),
                "X-Page-Size": str(params.page_size),
                "X-Total-Pages": str(total_pages),
    # (excerpt = lines 254-263)

## Notes

- Reusable for the OData service document only indirectly (the service document is normally unpaged). Not reusable for entity-set paging: `@odata.nextLink` + `$skip`/`$skiptoken` must be new code.
- Outline-only line ranges: `from_query_string` L128-191, `build_where_clause` L257-322, `build_order_by` L325-350, `build_count_sql` L353-370, `compose_where` L373-394, `build_scan_sql` L397-429, `build_page_sql` L432-481.
