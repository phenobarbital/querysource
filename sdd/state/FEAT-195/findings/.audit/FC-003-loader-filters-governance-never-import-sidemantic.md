---
id: FC-003
query_id: Q003
type: read
intent: "Where do the loader, filters and governance depend on sidemantic objects or formats?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-003 — Loader, filters and governance never import sidemantic; they only carry its shapes

## Summary

`loader.py` does path guarding, size cap, hashing, temp-file materialisation and an LRU of opaque `Any` layers; it parses nothing and validates no schema (Ossie/JSON-Schema validation happens inside sidemantic). Its only sidemantic trace is the suffix map `{"ossie": ".ossie.yaml", "sidemantic": ".yml"}`, there because sidemantic detects format by file name. `filters.py` is pure sqlglot (lazy import): structured and string filters are validated against catalog dimensions and rendered to dialect SQL strings with `model.field` as table+column. `governance.py` is PBAC (navigator-auth) plus role-keyed `row_filters` that are returned as ordinary filters; it has no sidemantic dependency at all.

## Citations

- path: `querysource/semantic/loader.py`
  lines: 20-21
  symbol: `_SUFFIX`
  excerpt: |
    CacheKey = tuple[str, str, str, str | None]
    _SUFFIX = {"ossie": ".ossie.yaml", "sidemantic": ".yml"}

- path: `querysource/semantic/loader.py`
  lines: 37-72
  symbol: `ModelLoader.resolve`
  excerpt: |
    document = yaml.safe_dump(definition, sort_keys=True).encode()
    digest = hashlib.sha256(document).hexdigest()
    source_path = self._materialize(resolved_bytes, resource.semantic.format, digest)
    ...
    model_version=f"{revision}:{hashlib.sha256(resolved_bytes).hexdigest()[:12]}",

- path: `querysource/semantic/loader.py`
  lines: 101-115
  symbol: `ModelLoader.cached`
  excerpt: |
    def cached(self, key: CacheKey) -> Any | None:
    def store(self, key: CacheKey, layer: Any) -> None:

- path: `querysource/semantic/filters.py`
  lines: 43-50
  symbol: `FilterValidator.render`
  excerpt: |
    def render(self, filters: list[SemanticFilter | str]) -> list[str]:
        """Return Sidemantic filter strings; raises SemanticRequestError."""

- path: `querysource/semantic/filters.py`
  lines: 99-135
  symbol: `FilterValidator._render_string`
  excerpt: |
    expression = sqlglot.parse_one(text, dialect=self._dialect)
    if not isinstance(expression, exp.Condition): ...
    if any(isinstance(node, (exp.Subquery, exp.Select, exp.Command)) for node in expression.walk()): ...
    if not names & ALLOWED_FUNCTIONS: ...
    column.replace(self._column(self.resolve_field(column_name), exp))
    return expression.sql(dialect=self._dialect)

- path: `querysource/semantic/governance.py`
  lines: 179-192
  symbol: `governance_filters`
  excerpt: |
    for key, block in row_filters.items():
        if key == "default" or key in roles:
            filters.extend(block)

- path: `querysource/semantic/governance.py`
  lines: 89-110
  symbol: `enforce_query`
  excerpt: |
    decision = await check(request, principal, slug, "semantic:execute", logger=logger)
    decision = await check(request, principal, f"{slug}:metric:{metric}", "semantic:use", logger=logger)

## Notes

- `FilterValidator` could return sqlglot expressions instead of strings for a native compiler (no second parse); today the string is re-parsed by sidemantic.
- Filters only resolve against *dimensions*; there is no metric (HAVING) filter in the QuerySource contract.
- `[cross-lane: type=wiki_query, intent=locate where governance_filters output is merged into the request and where get_compiler is called (querysource/providers/semantic.py, semantic/api.py, catalog handler)]`
