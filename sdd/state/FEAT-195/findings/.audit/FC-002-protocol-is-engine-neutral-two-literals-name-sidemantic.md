---
id: FC-002
query_id: Q002
type: read
intent: "What contract must a replacement compiler satisfy?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-002 — The `SemanticCompiler` Protocol is engine-neutral; two `Literal` fields and one error text name sidemantic

## Summary

The Protocol has two methods (`compile`, `catalog`) over pydantic models that carry no sidemantic objects, so a second implementation can be dropped in without touching callers. Sidemantic leaks into the public resource contract in two places: `SemanticDefinition.format: Literal["ossie", "sidemantic"]` and `SemanticDefinition.compiler: Literal["sidemantic"]` (both default-valued; `extra="forbid"`). Stored slugs therefore may contain `format: sidemantic` and `compiler: sidemantic` literally. `SemanticCompilerUnavailable` (501) tells the caller to install `querysource[semantic]`.

## Citations

- path: `querysource/semantic/protocol.py`
  lines: 9-19
  symbol: `SemanticCompiler`
  excerpt: |
    @runtime_checkable
    class SemanticCompiler(Protocol):
        def compile(self, model: SemanticModelRef, request: SemanticQuery, target: CompilationTarget) -> CompiledQuery:
        def catalog(self, model: SemanticModelRef, target: CompilationTarget) -> list[CatalogField]:

- path: `querysource/semantic/models.py`
  lines: 106-113
  symbol: `SemanticDefinition`
  excerpt: |
    model_config = ConfigDict(extra="forbid")
    format: Literal["ossie", "sidemantic"] = "ossie"
    compiler: Literal["sidemantic"] = "sidemantic"
    definition: str | dict[str, Any]
    scope: str | None = None

- path: `querysource/semantic/models.py`
  lines: 58-68
  symbol: `SemanticQuery`
  excerpt: |
    metrics: list[str]; dimensions: list[str]
    filters: list[SemanticFilter | str]
    time_grain: str | None = None
    order_by: list[str]; limit: int | None = None; offset: int = 0

- path: `querysource/semantic/models.py`
  lines: 144-177
  symbol: `SemanticModelRef`
  excerpt: |
    class SemanticModelRef(BaseModel):   # slug, revision, format, scope, source_path, model_version, warnings
    class CompilationTarget(BaseModel):  # connection, driver, dialect, user_attributes, default_limit, max_limit
    class CompiledQuery(BaseModel):      # sql, parameters, connection, dialect, model_version, metrics, dimensions, warnings

- path: `querysource/semantic/models.py`
  lines: 12-27
  symbol: `FILTER_OPS`
  excerpt: |
    FILTER_OPS = ("=", "!=", ">", ">=", "<", "<=", "in", "not in", "between", "like", "ilike", "is null", "is not null")
    TIME_GRAINS = ("day", "week", "month", "quarter", "year")

- path: `querysource/semantic/exceptions.py`
  lines: 35-57
  symbol: `SemanticCompilerUnavailable`
  excerpt: |
    message or "Semantic compiler unavailable: install querysource[semantic]", code=501
    class SemanticFieldDenied(SemanticError):
        """PBAC or Sidemantic security denied a metric/dimension; names the field."""

## Notes

- `CompilationTarget.user_attributes` exists only to feed sidemantic `security:` blocks.
- `SemanticModelRef.source_path` (a file path) is a sidemantic-shaped input: `load_from_file` is path-only, hence the temp-file materialisation in the loader (FC-003).
