---
id: FC-001
query_id: Q001
type: read
intent: "Which sidemantic APIs does the compiler adapter call, and what does it delegate?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — The adapter delegates model parsing, SQL generation and `security:` to sidemantic; name resolution is already ours

## Summary

`SidemanticCompiler` is the only module importing sidemantic (lazily, 4 import sites). It delegates three things: loading the model document (`load_from_file`, including the Ossie importer and scope selection), SQL generation (`SemanticLayer.compile`, which also applies `default_limit`/`max_limit` and `user_attributes` security), and the `SecurityError` type. Everything else — bare-name qualification, `__grain` suffix handling, `time_grain` rewrite, `order_by` validation, limit capping with warning, catalog listing, error mapping — is QuerySource code that only reads `layer.list_models()`, `layer.get_model()` and `.metrics/.dimensions` attributes (`name`, `type`, `agg`, `description`). `get_compiler()` accepts exactly one name, `"sidemantic"`.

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

## Notes

- Filters reach sidemantic as SQL strings already rendered by our `FilterValidator` (FC-003); sidemantic re-parses them and maps `orders.region` to the physical column.
- Time grains are passed as `<dim>__<grain>` names; DATE_TRUNC rendering is sidemantic's.
- The loader cache stores the sidemantic `SemanticLayer` object keyed by `(model_version, dialect, format, scope)`.
