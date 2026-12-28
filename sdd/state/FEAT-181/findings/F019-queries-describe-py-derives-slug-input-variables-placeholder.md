---
id: F019
query_id: "Q033"
type: read
intent: "Describe query engine (column introspection)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-019]
---

# F019 — queries/describe.py: derives slug INPUT variables (placeholders/conditions), not output column types

## Summary

`querysource/queries/describe.py` (297 lines) is a pure-function engine for the describe payload: `extract_placeholders`, `build_variables` (inputs from `cond_definition` / `conditions` / placeholders, typed through `normalize_type` against `CANONICAL_TYPES`), `redact_payload` (`query_raw` needs `slug:describe_raw`; admin-only fields) and `describe_slug`, which returns the model fields plus `derived.capabilities = {fields, filtering, ordering, grouping, user_filtering, qry_options}`. It does NOT introspect output columns. `CANONICAL_TYPES` (literal, integer, float, numeric, decimal, epoch, boolean, string, field, date, datetime, timestamp, uuid, array, json, numrange, int4range, int8range) is the closest existing type vocabulary and applies to INPUT variables declared in `cond_definition`.

## Citations

- path: `querysource/queries/describe.py`
  lines: 23-29
  symbol: `CANONICAL_TYPES / CANONICAL_ALIASES`
  excerpt: |
    CANONICAL_TYPES: frozenset[str] = frozenset({
        "literal", "integer", "float", "numeric", "decimal", "epoch", "boolean", "string",
        "field", "date", "datetime", "timestamp", "uuid", "array", "json",
        "numrange", "int4range", "int8range",
    })
    CANONICAL_ALIASES: dict[str, str] = {"int": "integer", "varchar": "string"}
    KEYWORD_TYPES: frozenset[str] = frozenset({"date", "datetime", "timestamp"})

- path: `querysource/queries/describe.py`
  lines: 34-42
  symbol: `RAW_FIELDS / ADMIN_FIELDS`
  excerpt: |
    RAW_FIELDS: tuple[str, ...] = ("query_raw",)
    ADMIN_FIELDS: tuple[str, ...] = (
        "dwh_info",
        "dwh_scheduler",
        "cache_options",
        "created_by",
        "updated_by",
        "user_filter_options",
    )

- path: `querysource/queries/describe.py`
  lines: 48-58
  symbol: `DescribeVariable`
  excerpt: |
    class DescribeVariable(BaseModel):
        """One user-facing input of a slug."""
    
        model_config = ConfigDict(frozen=True)
        name: str
        type: str | None = None
        raw_type: str | None = None
        default: Any = None
        required: bool
        source: VariableSource
    # (excerpt = lines 48-57)

- path: `querysource/queries/describe.py`
  lines: 104-112
  symbol: `normalize_type`
  excerpt: |
    def normalize_type(raw_type: str | None) -> str | None:
        """Canonical lowercase type or None (aliases int→integer, varchar→string)."""
        if raw_type is None:
            return None
        lowered = str(raw_type).strip().lower()
        lowered = CANONICAL_ALIASES.get(lowered, lowered)
        if lowered in CANONICAL_TYPES:
            return lowered
        return None

- path: `querysource/queries/describe.py`
  lines: 237-297
  symbol: `describe_slug`
  excerpt: |
        capabilities = {
            "fields": base.get("fields") or [],
            "filtering": base.get("filtering") or {},
            "ordering": base.get("ordering") or [],
            "grouping": base.get("grouping") or [],
            "user_filtering": bool(base.get("user_filtering") or False),
            # Deprecated alias (FEAT-184): same value as user_filtering, removed in 5.4.0.
            "h_filtering": bool(base.get("user_filtering") or False),
            "qry_options": base.get("qry_options") or {},
            "refresh_param": "refresh",
    # (excerpt = lines 269-278)

## Notes

- `cond_definition` maps column/variable name -> type for the parser (used to cast filter values); for slugs that declare it, it is a partial, author-maintained column->type map that a CSDL builder could use as a hint, but it describes filterable inputs, not the result projection.
- Slug inputs with `required: True` (`DescribeVariable.required`) identify slugs that cannot be plain entity sets.
