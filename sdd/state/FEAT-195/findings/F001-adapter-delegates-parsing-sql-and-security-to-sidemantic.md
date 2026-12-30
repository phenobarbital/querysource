---
id: F001
query_id: Q001
type: read
intent: "Which sidemantic APIs does the compiler adapter call, and what does it delegate?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-001, FC-002, FC-004, FW-002]
---

# F001 — The adapter delegates model parsing, SQL generation and `security:` to sidemantic; name resolution is already ours

## Summary

`SidemanticCompiler` is the only module importing sidemantic (lazily, 4 import sites). It delegates three things: loading the model document (`load_from_file`, including the Ossie importer and scope selection), SQL generation (`SemanticLayer.compile`, which also applies `default_limit`/`max_limit` and `user_attributes` security), and the `SecurityError` type. Everything else — bare-name qualification, `__grain` suffix handling, `time_grain` rewrite, `order_by` validation, limit capping with warning, catalog listing, error mapping — is QuerySource code that only reads `layer.list_models()`, `layer.get_model()` and `.metrics/.dimensions` attributes (`name`, `type`, `agg`, `description`). `get_compiler()` accepts exactly one name, `"sidemantic"`.

The Protocol has two methods (`compile`, `catalog`) over pydantic models that carry no sidemantic objects, so a second implementation can be dropped in without touching callers. Sidemantic leaks into the public resource contract in two places: `SemanticDefinition.format: Literal["ossie", "sidemantic"]` and `SemanticDefinition.compiler: Literal["sidemantic"]` (both default-valued; `extra="forbid"`). Stored slugs therefore may contain `format: sidemantic` and `compiler: sidemantic` literally. `SemanticCompilerUnavailable` (501) tells the caller to install `querysource[semantic]`.

Outside `sdd/`, `sidemantic` appears in: `querysource/semantic/` (`compilers/sidemantic.py`, `compilers/__init__.py`, `models.py`, `loader.py`, and docstring-only mentions in `__init__.py`, `filters.py`, `exceptions.py`), seven test modules, `docs/SEMANTIC_LAYER.md`, `pyproject.toml:189` and `uv.lock`. No match in `CHANGES.rst` or `README.md`. `duckdb` is never imported by the semantic package (only the one test that monkeypatches `duckdb.connect`); the other duckdb hits are the unrelated Iceberg/DeltaTable providers. `sqlglot>=30.1`, `jsonschema>=4.22.0` and `pydantic>=2,<3` are already in the **core** dependency list, so the `semantic` extra would be left holding nothing once sidemantic goes.

`wikitoolkit symbols blast` shows `SidemanticCompiler` (class, L81-310) is instantiated only by `get_compiler` (L7-27, default `name="sidemantic"`, any other name rejected) and one test fixture. `get_compiler` in turn is called by `SemanticCatalog.catalog` (handler, L24-96) and by tests. The wiki page for the adapter states it is "The ONLY module importing sidemantic (lazily)"; its public surface is exactly the two Protocol methods `compile` and `catalog`, plus helpers for qualification, time-grain suffixes (`dim__month`), order-by validation and a `CompileOnlyAdapter` built on a sidemantic base class. The blast output did not list `querysource/providers/semantic.py` — not confirmed whether the provider reaches the compiler by another path.

## Citations

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 30-44
  symbol: `_sidemantic`
  excerpt: |
    def _sidemantic() -> Any:
        try:
            import sidemantic  # noqa: PLC0415
        except ImportError as exc:
            raise SemanticCompilerUnavailable() from exc
    ...
    from sidemantic.core.semantic_layer import SecurityError  # noqa: PLC0415

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 47-78
  symbol: `compile_only_adapter_class`
  excerpt: |
    from sidemantic.db.base import BaseDatabaseAdapter  # noqa: PLC0415
    class CompileOnlyAdapter(BaseDatabaseAdapter):
        """Never executes; ``dialect`` returns the target dialect."""

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 94-123
  symbol: `SidemanticCompiler._layer`
  excerpt: |
    key = (model.model_version, target.dialect, model.format, model.scope)
    from sidemantic import SemanticLayer  # noqa: PLC0415
    from sidemantic.loaders import load_from_file  # noqa: PLC0415
    if model.format == "ossie":
        options = {"ossie_scope_id": model.scope,
                   "ossie_adapter_options": {"target_dialect": target.dialect}}
    layer = SemanticLayer(connection=adapter, dialect=target.dialect, auto_register=False,
                          default_limit=target.default_limit, max_limit=target.max_limit)
    load_from_file(layer, model.source_path, **options)

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 224-282
  symbol: `SidemanticCompiler.compile`
  excerpt: |
    sql = layer.compile(metrics=metrics or None, dimensions=dimensions or None,
        filters=filters or None, order_by=order_by or None, limit=limit,
        offset=request.offset or None, dialect=target.dialect,
        user_attributes=target.user_attributes)
    except _security_error() as exc:
        raise SemanticFieldDenied("security") from exc

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 125-222
  symbol: `SidemanticCompiler.qualify`
  excerpt: |
    def _fields(self, layer) -> tuple[dict, dict]:   # reads layer.list_models()/get_model()
    def _split_grain(name)                            # "dim__month" -> ("dim", "month")
    def qualify(self, layer, names, *, kind)          # unknown / ambiguous -> SemanticRequestError
    def _apply_time_grain(self, layer, dimensions, grain)
    def _qualify_order_by(self, layer, order_by)      # regex _ORDER_BY, no free-form SQL

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 284-310
  symbol: `SidemanticCompiler.catalog`
  excerpt: |
    type=getattr(metric, "agg", None) or getattr(metric, "type", None),
    granularities=list(TIME_GRAINS) if is_time else [],

- path: `querysource/semantic/compilers/__init__.py`
  lines: 7-27
  symbol: `get_compiler`
  excerpt: |
    def get_compiler(name: str = "sidemantic") -> SemanticCompiler:
        if name != "sidemantic":
            raise SemanticResourceError(f"Unknown semantic compiler: {name}")
        from .sidemantic import SidemanticCompiler
        return SidemanticCompiler(get_loader())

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

- path: `pyproject.toml`
  lines: 188-191
  symbol: `semantic` (optional-dependencies)
  excerpt: |
    semantic = [
        "sidemantic[ossie]>=0.12.0,<0.13",
        "sqlglot>=30.1",
    ]

- path: `pyproject.toml`
  lines: 74-121
  symbol: `dependencies`
  excerpt: |
    "jsonschema>=4.22.0",      # line 74
    "pydantic>=2,<3",          # line 120
    "sqlglot>=30.1",           # line 121

- path: `tests/semantic/conftest.py`
  lines: 43-46
  symbol: `sidemantic_available`
  excerpt: |
    @pytest.fixture
    def sidemantic_available():
        return pytest.importorskip("sidemantic")

- path: `tests/handlers/test_semantic_catalog.py`
  lines: 5-141
  symbol: `test_catalog_returns_payload_and_redacts_denied_fields`
  excerpt: |
    from semantic.conftest import fake_evaluator, sidemantic_available  # noqa: F401
      format: sidemantic

- path: `tests/providers/test_semantic_provider.py`
  lines: 12-12
  symbol: `pytestmark`
  excerpt: |
    pytestmark = pytest.mark.usefixtures("sidemantic_available")

- path: `tests/semantic/test_api.py`
  lines: 11-11
  symbol: `sidemantic_available` (fixture use)
  excerpt: |
    sidemantic_available, semantic_definitions, monkeypatch: pytest.MonkeyPatch

- path: `tests/semantic/test_loader.py`
  lines: 14-19
  symbol: `_resource`
  excerpt: |
    "semantic": {"format": "sidemantic", "definition": definition},

- path: `tests/integration/test_semantic_postgres.py`
  lines: 21-29
  symbol: module
  excerpt: |
    sidemantic = pytest.importorskip("sidemantic")
      format: sidemantic

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 81-310
  symbol: `SidemanticCompiler`
  wiki: `querysource::file:querysource/semantic/compilers/sidemantic.py`
  excerpt: |
    class SidemanticCompiler: SemanticCompiler implementation backed by Sidemantic's compile-only layer.
        _layer, _fields, _split_grain, qualify, _apply_time_grain, _qualify_order_by, compile, catalog
    def _sidemantic(), _security_error(), compile_only_adapter_class()

- path: `querysource/handlers/semantic.py`
  lines: 24-96
  symbol: `SemanticCatalog.catalog`
  wiki: blast distance 1 from `get_compiler`

- path: `tests/semantic/test_sidemantic_compiler.py`
  lines: 79-83, 102-107
  symbol: `compiler` (fixture), `test_get_compiler_unknown_name`

- path: `tests/integration/test_semantic_postgres.py`
  lines: 93-106
  symbol: `test_semantic_catalog_end_to_end`

## Notes

- Filters reach sidemantic as SQL strings already rendered by our `FilterValidator` (F002); sidemantic re-parses them and maps `orders.region` to the physical column.
- Time grains are passed as `<dim>__<grain>` names; DATE_TRUNC rendering is sidemantic's.
- The loader cache stores the sidemantic `SemanticLayer` object keyed by `(model_version, dialect, format, scope)`.

- `CompilationTarget.user_attributes` exists only to feed sidemantic `security:` blocks.
- `SemanticModelRef.source_path` (a file path) is a sidemantic-shaped input: `load_from_file` is path-only, hence the temp-file materialisation in the loader (F002).

- sidemantic is not installed in the repo `.venv`, so every `sidemantic_available` test is currently **skipped** locally: compiler, provider, API, catalog-handler and integration tests do not run. A native compiler would un-skip them.
- `uv.lock` carries `sidemantic 0.12.0` and its transitive set (duckdb, antlr4, typer, …) only through the `semantic` extra.
- `[cross-lane: type=git_log, intent=which released tags first shipped the semantic extra and whether CHANGES.rst announced it]`

- Blast edges are "inferred" provenance for the direct callers; treat as a lower bound.
- `wikitoolkit symbols blast get_compiler` by bare name returned no results; the full symbol id was needed.
- [cross-lane: type=grep, intent=find every call of get_compiler( and SemanticCompiler under querysource/ — confirm how querysource/providers/semantic.py obtains the compiler]
- [cross-lane: type=read, intent=compile_only_adapter_class and _security_error in sidemantic.py — which sidemantic base classes/exceptions are subclassed or caught]
