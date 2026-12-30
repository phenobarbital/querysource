---
id: FW-002
query_id: Q014
type: wiki_query
intent: "Who calls get_compiler / SidemanticCompiler (blast radius) and the semantic provider"
executed_at: 2026-12-30T00:07:42Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-002 — The compiler is reached only through get_compiler; blast radius is one handler plus tests

## Summary

`wikitoolkit symbols blast` shows `SidemanticCompiler` (class, L81-310) is instantiated only by `get_compiler` (L7-27, default `name="sidemantic"`, any other name rejected) and one test fixture. `get_compiler` in turn is called by `SemanticCatalog.catalog` (handler, L24-96) and by tests. The wiki page for the adapter states it is "The ONLY module importing sidemantic (lazily)"; its public surface is exactly the two Protocol methods `compile` and `catalog`, plus helpers for qualification, time-grain suffixes (`dim__month`), order-by validation and a `CompileOnlyAdapter` built on a sidemantic base class. The blast output did not list `querysource/providers/semantic.py` — not confirmed whether the provider reaches the compiler by another path.

## Citations

- path: `querysource/semantic/compilers/__init__.py`
  lines: 7-27
  symbol: `get_compiler`
  wiki: `querysource::sym:querysource/semantic/compilers/__init__.py#get_compiler` (score 1.00)
  excerpt: |
    def get_compiler(name: str = "sidemantic") -> SemanticCompiler:
        ...  # only "sidemantic" is supported
        from .sidemantic import SidemanticCompiler
        return SidemanticCompiler(get_loader())

- path: `querysource/semantic/compilers/sidemantic.py`
  lines: 81-310
  symbol: `SidemanticCompiler`
  wiki: `querysource::file:querysource/semantic/compilers/sidemantic.py`
  excerpt: |
    class SidemanticCompiler: SemanticCompiler implementation backed by Sidemantic's compile-only layer.
        _layer, _fields, _split_grain, qualify, _apply_time_grain, _qualify_order_by, compile, catalog
    def _sidemantic(), _security_error(), compile_only_adapter_class()

- path: `querysource/semantic/protocol.py`
  symbol: `SemanticCompiler`
  wiki: `querysource::file:querysource/semantic/protocol.py`
  excerpt: |
    def compile(self, model: SemanticModelRef, request: SemanticQuery, target: CompilationTarget) -> CompiledQuery
    def catalog(self, model: SemanticModelRef, target: CompilationTarget) -> list[CatalogField]

- path: `querysource/handlers/semantic.py`
  lines: 24-96
  symbol: `SemanticCatalog.catalog`
  wiki: blast distance 1 from `get_compiler`

- path: `tests/semantic/test_sidemantic_compiler.py`
  lines: 79-83, 102-107
  symbol: `compiler` (fixture), `test_get_compiler_unknown_name`

- path: `tests/handlers/test_semantic_catalog.py`
  lines: 141-182
  symbol: `test_catalog_returns_payload_and_redacts_denied_fields` (+3 catalog tests)

- path: `tests/integration/test_semantic_postgres.py`
  lines: 93-106
  symbol: `test_semantic_catalog_end_to_end`

## Notes

- Blast edges are "inferred" provenance for the direct callers; treat as a lower bound.
- `wikitoolkit symbols blast get_compiler` by bare name returned no results; the full symbol id was needed.
- [cross-lane: type=grep, intent=find every call of get_compiler( and SemanticCompiler under querysource/ — confirm how querysource/providers/semantic.py obtains the compiler]
- [cross-lane: type=read, intent=compile_only_adapter_class and _security_error in sidemantic.py — which sidemantic base classes/exceptions are subclassed or caught]
