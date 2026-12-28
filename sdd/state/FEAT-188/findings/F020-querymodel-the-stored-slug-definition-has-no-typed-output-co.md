---
id: F020
query_id: "Q034"
type: read
intent: "Query definition model: fields declared on a slug (attributes, cond_definition, dtypes)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-020]
---

# F020 — QueryModel: the stored slug definition has no typed output-column schema

## Summary

`querysource/models.py` (129 lines). `QueryModel` (asyncdb `Model`, table `QS_QUERIES_SCHEMA.QS_QUERIES_TABLE`, pk `query_slug`) fields relevant to OData: `fields: List[str]`, `filtering: dict`, `ordering: List[str]`, `grouping: List[str]`, `conditions: dict`, `cond_definition: dict`, `attributes: dict`, `columns_definition: List[str]` (declared output columns of a multi-query, names only), `user_filtering: bool` + `user_filter_options: dict` (FEAT-184), `query_raw`, `provider` (default `db`), `parser`, `is_cached`/`cache_timeout`, `program_id`/`program_slug` (default `default`). `QueryObject` (ClassDict passed to parsers) carries `fields, ordering, group_by, filter, where_cond, and_cond, querylimit, _limit, _offset`. No field holds column types, keys, or nullability.

## Citations

- path: `querysource/models.py`
  lines: 24-46
  symbol: `QueryObject`
  excerpt: |
        ## filter
        filter: Optional[dict]
        where_cond: Optional[dict]
        and_cond: Optional[dict]
        hierarchy: Optional[list]
        # Limiting Query:
        querylimit: Optional[int]
        _limit: Optional[int]
        _offset: Optional[int]
    # (excerpt = lines 36-44)

- path: `querysource/models.py`
  lines: 49-63
  symbol: `QueryModel`
  excerpt: |
    class QueryModel(Model):
        query_slug: str = Field(required=True, primary_key=True)
        description: str = Field(required=False, default=None)
        # Source and primary attributes:
        source: Optional[str] = Field(required=False)
        params: Optional[dict] = Field(required=False, db_type='jsonb', default_factory=dict)
        attributes: Optional[dict] = Field(
    # (excerpt = lines 49-55)

- path: `querysource/models.py`
  lines: 62-75
  symbol: `QueryModel (fields/filtering/ordering/columns_definition)`
  excerpt: |
        fields: List[str] = Field(required=False, db_type='array', default_factory=list)
        filtering: Optional[dict] = Field(required=False, db_type='jsonb', default_factory=dict)
        ordering: List[str] = Field(required=False, db_type='array', default_factory=list)
        grouping: List[str] = Field(required=False, db_type='array', default_factory=list)
        columns_definition: List[str] = Field(
            required=False,
            db_type='array',
            default_factory=list,
            comment='Declared output columns of a multi-query definition (HEAD/PATCH inspection).',
        )
    # (excerpt = lines 65-74)

- path: `querysource/models.py`
  lines: 81-91
  symbol: `QueryModel.user_filtering / user_filter_options`
  excerpt: |
        user_filtering: bool = Field(
            required=False,
            default=False,
            comment="Per-user automatic filtering compiled from user_filter_options (FEAT-184).",
        )
        user_filter_options: Optional[dict] = Field(
            required=False,
            db_type="jsonb",
            default_factory=dict,
            comment="Typed rule list: {rules, program, bypass} (FEAT-184).",
    # ... (excerpt = lines 81-90)

- path: `querysource/models.py`
  lines: 101-103
  symbol: `QueryModel.program_id / program_slug`
  excerpt: |
        ## Program Information:
        program_id: int = Field(required=True, default=1)
        program_slug: str = Field(required=True, default='default')

- path: `querysource/models.py`
  lines: 123-129
  symbol: `QueryModel.Meta`
  excerpt: |
        class Meta:
            driver = 'pg'
            name = QS_QUERIES_TABLE
            schema = QS_QUERIES_SCHEMA
            strict = True
            frozen = False
            remove_nulls = True  # Auto-remove nullable (with null value) fields

## Notes

- CSDL requires an entity `Key`: nothing in the model names a key column -> a synthetic key or a new declared attribute is needed [cross-lane: type=external, intent=does Power Query OData.Feed require a Key per EntityType and how do servers expose keyless sets].
- Ownership dimension is `program_slug` (plus the FEAT-147 tenant store, FC-021/FC-022) — there is no `client` column.
- `Meta.strict = True`: adding a declared-schema field means a model + DDL change, or reuse of the free-form `attributes` jsonb (already read for `attributes["columns"]` by the describe handler, FC-009).
