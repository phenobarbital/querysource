---
id: F010
query_id: Q016
type: grep
intent: "Follow-up to F001: confirm how querysource/providers/semantic.py obtains the compiler"
executed_at: 2026-12-30T00:00:00Z
duration_ms: 0
parent_id: F001
depth: 1
---

# F010 — Provider and catalog handler both reach the compiler only through `get_compiler(resource.semantic.compiler)`

## Summary

A grep for `get_compiler` and `.compile(` under `querysource/` returns three call sites outside the compilers package: the provider compiles the request (`compiler.compile(model, merged, target)`) and reads the catalog for filter validation, and the catalog handler lists fields. All three pass the stored `resource.semantic.compiler` value. No other module builds a compiler. `CHANGES.rst` has no entry mentioning the semantic layer or the `semantic` extra.

## Citations

- path: `querysource/providers/semantic.py`
  lines: 115-124
  symbol: `get_compiler` call in the provider
  excerpt: |
    compiler = get_compiler(self.resource.semantic.compiler)
    ...
    self.compiled = compiler.compile(model, merged, target)

- path: `querysource/providers/semantic.py`
  lines: 194
  symbol: provider catalog lookup
  excerpt: |
    catalog = {field.name: field.type for field in get_compiler(self.resource.semantic.compiler).catalog(model, target)}

- path: `CHANGES.rst`
  lines: 1-300
  symbol: release notes
  excerpt: |
    (no line mentions the semantic layer or the `semantic` extra)

## Notes

- Closes the "not confirmed" item in F001: swapping the object `get_compiler` returns changes the engine for the provider and the handler at once.
- A stored slug that carries `compiler: sidemantic` reaches `get_compiler("sidemantic")` verbatim, so that name must keep resolving (or be migrated) after the replacement.
