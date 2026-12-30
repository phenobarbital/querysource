---
id: FC-004
query_id: Q004
type: grep
intent: "Complete list of sidemantic / jsonschema / duckdb touchpoints outside sdd/"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — Touch list: 6 source files, 7 test files, 1 doc, pyproject; sqlglot/jsonschema/pydantic are already core dependencies

## Summary

Outside `sdd/`, `sidemantic` appears in: `querysource/semantic/` (`compilers/sidemantic.py`, `compilers/__init__.py`, `models.py`, `loader.py`, and docstring-only mentions in `__init__.py`, `filters.py`, `exceptions.py`), seven test modules, `docs/SEMANTIC_LAYER.md`, `pyproject.toml:189` and `uv.lock`. No match in `CHANGES.rst` or `README.md`. `duckdb` is never imported by the semantic package (only the one test that monkeypatches `duckdb.connect`); the other duckdb hits are the unrelated Iceberg/DeltaTable providers. `sqlglot>=30.1`, `jsonschema>=4.22.0` and `pydantic>=2,<3` are already in the **core** dependency list, so the `semantic` extra would be left holding nothing once sidemantic goes.

## Citations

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

## Notes

- sidemantic is not installed in the repo `.venv`, so every `sidemantic_available` test is currently **skipped** locally: compiler, provider, API, catalog-handler and integration tests do not run. A native compiler would un-skip them.
- `uv.lock` carries `sidemantic 0.12.0` and its transitive set (duckdb, antlr4, typer, …) only through the `semantic` extra.
- `[cross-lane: type=git_log, intent=which released tags first shipped the semantic extra and whether CHANGES.rst announced it]`
