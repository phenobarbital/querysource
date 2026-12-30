---
type: feature
base_branch: dev
projects: [querysource]
tags: [semantic-layer, licensing, sqlglot, sidemantic-removal, ossie, ai-parrot-alignment]
docs:
  policy: required
  pages: [wiki/users/semantic-models.md]
  api_modules: [querysource.semantic.compilers.native, querysource.semantic.models]
---

# Feature Specification: Native semantic compiler for QuerySource

**Feature ID**: FEAT-195
**Date**: 2026-12-30
**Author**: QuerySource maintainers
**Status**: draft
**Target version**: 5.5.0 (next minor)

## 1. Motivation & Business Requirements

### Problem Statement

The semantic layer shipped with an optional Sidemantic dependency in 5.2.6 through
5.4.0. The [proposal](../proposals/semantic-native-compiler.proposal.md) retires
that dependency under the project's clean-room policy. QuerySource must still
compile governed requests and expose a catalog without depending on ai-parrot,
which already depends on QuerySource. The reservation in `312beedc` belongs to
this slug. This spec changes the compiler decisions in [FEAT-175](semantic-layer.spec.md)
and retains its execution and authorization contracts.

### Goals

1. Port the attributed MIT compile core to the existing compiler protocol. Render
   deterministic PostgreSQL and BigQuery SQL using sqlglot.
2. Keep scope selection consistent across Ossie catalog, compilation and caches.
3. Enforce model access per request, including missing and null claims, alongside
   existing PBAC and role filters.
4. Give consumers of the retired format and compiler an actionable migration error
   at resource intake. Ship the native engine in the base distribution.

### Non-Goals (explicitly out of scope)

- Deferred: Rust/SemaFlow and a shared compiler package pending measured need.
- Deferred: verified SQL for MySQL, T-SQL, Oracle, SQLite and ANSI.
- Deferred: automatic conversion of Sidemantic resources.
- Deferred: Ossie 0.2 and Ossie relationships.
- No Jinja execution, policy side files, new datasource drivers or changes to PBAC.

## 2. Architectural Design

### Overview

A resource selects one model graph. Both catalog and query compilation consume
that graph. Identity and governance remain request-local. Only the provider
executes SQL through the existing connection.

### Component Diagram

```text
Stored YAML → SemanticResource.from_yaml → ModelLoader.resolve → immutable graph
                                            ↓
                  catalog ← NativeCompiler → qualify → plan → access → sqlglot
                      ↓                                                   ↓
                 field PBAC                                      CompiledQuery → QS
```

### Integration Points

| Existing component | Contract |
|---|---|
| Resource and factory | Parse stored YAML before compiler lookup. Default to Ossie format and native compiler. |
| Model loader | Keep file guards, content hashing, size limit and bounded LRU. Parse the exact bytes hashed in the existing worker thread. |
| Provider and Python API | Preserve request parameters, alias metadata, limit warnings, dry runs and execution-time reauthorization. |
| Catalog | Preserve slug visibility, datasource checks and field redaction. Select the same scope as compilation. Handle the specific migration error as described below. |

### Data Models

**Resource migration.** After safe YAML parsing and mapping checks, inspect
`semantic.format` and `semantic.compiler` together **before** Pydantic literal
validation. For either exact retired value `sidemantic`, raise
`SemanticMigrationError` (a `SemanticResourceError`, HTTP 400). Include the
following guidance only for affected keys, in this order.

- `semantic.format` — convert the model to native YAML and set `format: native`,
  or supply an Ossie document with `format: ossie`. Relabeling old YAML alone fails.
- `semantic.compiler` — set `compiler: native` or remove the key.

Use fixed messages. Never echo the document, input values, file path or credentials.
Do not load a model or call the factory on this path. Direct factory calls with
the retired name give the same compiler diagnostic. Other unknown values retain
their ordinary validation errors. The catalog checks visibility and slug PBAC
first, then catches this subclass before its broad `SemanticError` catch.
A visible authorized legacy slug returns 400. Hidden slugs and unrelated malformed
resource YAML keep the existing catalog 404. Scope failures during resolution
follow the model-error 400 path.

**Ossie selection** (`issue:e91c2bf78bcb`). Validate the full document against
the vendored Apache Ossie 0.1.1 schema. Require unique, nonblank
`semantic_model[].name` values. Scope selects a top-level name, independently of
the dataset name used for qualifying fields.

| Input | Result before graph construction |
|---|---|
| Exact case-sensitive `semantic.scope` | Select just that entry. No fallback to a dataset name or first entry. |
| Omitted or null scope | Accept exactly one entry and use its name as the effective scope. |
| Empty collection, blank selector, unknown name, duplicate names or ambiguous omission | Raise `SemanticResourceError` (400). Never retry without the selector. |
| Native format with non-null scope | Reject as an invalid resource (400). |

Lower only the selected entry. Support one dataset with a primary key, simple
ANSI_SQL field references and simple aggregates. Reject unsupported selected
constructs, including relationships, with 400. Only selected fields participate
in catalog, suggestions, bare-name resolution, qualified references, filters,
ordering and SQL. Include revision, content digest, format and effective scope
in graph cache identity and `model_version`. Encode the components unambiguously.
A hit cannot substitute a different scope. Keep any dialect-specific artifacts
separate. Never cache principals, access decisions or request predicates in a graph.

**Native format.** Use a closed `models` list of named tables with typed columns,
primary keys, dimensions, metrics and declared relationships. Resolve physical
columns from the graph. Use `agg` and `column` for aggregate inputs, reserve
`sql` for closed arithmetic over metrics, and reject cycles, unresolved keys
and ambiguous joins. Keep the optional per-model `security` block.

**Model access** (`issue:0af4a7d8c745`). For every model used by the query,
including joins, filters, ordering and derived dependencies, check its policy
before SQL emission. The catalog remains a PBAC-governed field listing.
A successful catalog lookup never authorizes execution.

1. Absent `security` adds no model restriction. A present block requires a
   principal and exactly one `access` key. Accept a strict boolean or a boolean
   expression. Missing principal denies even for literal true.
2. Parse expressions with Python `ast` in expression mode. Allow boolean literals,
   `and`, `or`, `not`, single `==` or `!=` comparisons between a direct
   `user_attributes.<claim>` and a literal, and `in` against literal lists or
   a list claim such as `'analyst' in user_attributes.roles`. Allow string,
   boolean and integer comparison literals. Reject calls, templates, nested
   access, subscripts, unknown names and any unlisted form. Never use `eval`.
3. Validate the entire tree and collect every claim before evaluating operators.
   Read from `governance.user_attributes(principal)`. An absent key or explicit
   `None` anywhere denies immediately, including under negation or in a branch
   that would short-circuit. Preserve `False`, zero and empty lists. Ignore
   unreferenced nulls. Never coerce unrelated types to make a comparison succeed.
4. Only boolean true grants access. Invalid policies, missing claims, type
   errors and false results raise `SemanticFieldDenied` (403) without claim
   values. Repeat on each request, including dry runs and cache hits.

### New Public Interfaces

Keep `SemanticCompiler.compile` and `catalog` unchanged. The only new caller-visible
error type is `SemanticMigrationError`. The graph and evaluator stay internal.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Resource migration | R7 | `SemanticResource.from_yaml` — verified: `querysource/semantic/models.py:133`. Does NOT Exist `SemanticMigrationError` (query: `grep -rn 'class SemanticMigrationError' querysource/`) | AC 1 | Dedicated error and boundary checks | ~35 |
| M2: Scoped graph | R7 | `ModelLoader.resolve` — verified: `querysource/semantic/loader.py:37`. Does NOT Exist `_lower_ossie` (query: `grep -rn 'def _lower_ossie' querysource/`) | AC 2 | Typed graph, validation and selection | ~300 |
| M3: Access checks | R7 | `user_attributes` — verified: `querysource/semantic/governance.py:45`. Does NOT Exist `_check_access` (query: `grep -rn 'def _check_access' querysource/semantic/`) | AC 3 | Private AST evaluator | ~90 |
| M4: Compiler and release | R7 | `FilterValidator.render` — verified: `querysource/semantic/filters.py:43`. Does NOT Exist `NativeCompiler` (query: `grep -rn 'class NativeCompiler' querysource/`) | AC 4, AC 5 | Port, AST binding, engine swap and packaging | ~480 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 4 · deferred 4 · est. new LOC 905

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Fixed 400 messages and ordered catalog catches | — |
| M2 | no | Scope rules and 400 contract in §2 | Verify ported graph validation and cache isolation |
| M3 | no | Whitelist and denial contract in §2 | Review all paths for fail-closed behavior |
| M4 | no | Existing protocol and AST filters | Review joins, authorization coverage and dialect output |

### Module 1: Resource migration

- **Path**: `querysource/semantic/models.py`, `querysource/semantic/exceptions.py`, `querysource/semantic/__init__.py`, `querysource/handlers/semantic.py`, `tests/semantic/test_models.py`, `tests/handlers/test_semantic_catalog.py`
- **Depends on**: Existing resource parser and catalog visibility checks.

Define the error and catalog mapping here. Activate the YAML diagnostic alongside
the new literals in M4 so existing resources remain usable until the engine swap.

**Interface Skeleton**

```python
class SemanticMigrationError(SemanticResourceError):  # verified: querysource/semantic/exceptions.py:23
    """Report retired keys with fixed migration guidance and status 400."""

class SemanticResource(BaseModel):  # verified: querysource/semantic/models.py:123
    """Validate the semantic resource envelope."""

    @classmethod
    def from_yaml(cls, text: str) -> SemanticResource:  # verified: querysource/semantic/models.py:133
        """Safely parse YAML and diagnose both legacy keys before validation."""

async def catalog(self, request: web.Request) -> web.Response:  # verified: querysource/handlers/semantic.py:24
    """Map authorized migration errors to 400 while preserving visibility rules."""
```

### Module 2: Scoped graph

- **Path**: `querysource/semantic/graph.py`, `querysource/semantic/schemas/ossie-0.1.1.schema.json`, `querysource/semantic/loader.py`, `querysource/semantic/models.py`, `tests/semantic/test_loader.py`
- **Depends on**: Existing loader and resource model.

Port the typed graph and Ossie subset into `querysource/semantic/graph.py`.
Keep graph types private to the semantic package. Replace temporary paths in
`SemanticModelRef` with the immutable graph. Keep imports acyclic and load
schema data lazily. No dependency on M1's migration error.

**Interface Skeleton**

```python
class SemanticModelRef(BaseModel):  # verified: querysource/semantic/models.py:144
    """Bind the selected graph to its slug, revision, format, scope and version."""

def resolve(self, slug: str, revision: str, resource: SemanticResource) -> SemanticModelRef:  # verified: querysource/semantic/loader.py:37
    """Guard paths and sizes, validate and select scope, then cache the graph or raise 400."""

def _lower_ossie(document: dict[str, Any], scope: str | None) -> SemanticGraph:
    """Reject invalid or ambiguous scope and lower only the selected dataset."""
```

### Module 3: Access checks

- **Path**: `querysource/semantic/access.py`, `tests/semantic/test_native_compiler.py`
- **Depends on**: Existing governance identity and denial types.

Implement the private evaluator in `querysource/semantic/access.py`. Use existing
principal attributes. No dependency on graph types.

**Interface Skeleton**

```python
def _check_access(security: object, user_attributes: dict[str, Any] | None) -> None:
    """Check a present policy completely and deny missing or null claims with 403."""
```

### Module 4: Compiler and release

- **Path**: `querysource/semantic/compilers/native.py`, `querysource/semantic/compilers/__init__.py`, `querysource/semantic/compilers/sidemantic.py`, `querysource/semantic/filters.py`, `querysource/semantic/models.py`, `querysource/semantic/loader.py`, `pyproject.toml`, `uv.lock`, `tests/semantic/conftest.py`, `tests/semantic/test_native_compiler.py`, `tests/semantic/test_sidemantic_compiler.py`, `tests/semantic/test_api.py`, `tests/semantic/test_filters.py`, `tests/providers/test_semantic_provider.py`, `tests/integration/test_semantic_postgres.py`, `docs/SEMANTIC_LAYER.md`, `CHANGES.rst`, `wiki/users/semantic-models.md`
- **Depends on**: M1, M2 and M3.

Port the engine from ai-parrot, retain attribution and record
source revision `0e916003e8`. Keep qualification, grain suffixes and ordering
validation. Resolve every filter column to its planned physical expression before
joining caller and role predicates with AND. Preserve grouping and quoted literals.
Reject unsafe fan-out. Use aliases matching provider column metadata. Render the
completed AST once per query. Replace the old adapter, fixtures and skip conditions
in the same switch. Update manifests, lockfile, release notes and §10 documentation.

**Interface Skeleton**

```python
def get_compiler(name: str = "native") -> SemanticCompiler:  # verified: querysource/semantic/compilers/__init__.py:7
    """Load the native engine lazily and reject retired or unknown names with 400."""

class NativeCompiler:
    """Compile requests using the selected graph without executing SQL."""

    def compile(self, model: SemanticModelRef, request: SemanticQuery, target: CompilationTarget) -> CompiledQuery:  # verified: querysource/semantic/protocol.py:13
        """Check model access, reject invalid requests and emit governed SQL."""

    def catalog(self, model: SemanticModelRef, target: CompilationTarget) -> list[CatalogField]:  # verified: querysource/semantic/protocol.py:18
        """List only fields from the selected graph with type and grain metadata."""

def render(self, filters: list[SemanticFilter | str]) -> list[exp.Expression]:  # verified: querysource/semantic/filters.py:43
    """Validate field references, operators, functions and counts before returning ASTs."""
```

## Worktree Strategy

Use one FEAT-195 feature worktree with per-task sub-worktrees. M4 depends on
M1's error, M2's resolved graph and M3's evaluator. Serialize edits to
`models.py`, `loader.py` and `test_native_compiler.py` wherever shared.
M3 can proceed independently of M1 and M2. M4 owns
the exclusive `uv.lock` refresh (`parallel: false`). No cross-feature prerequisite.

## 4. Test Specification

### Unit Tests

| Test | Module | Required assertions |
|---|---|---|
| Retired values | M1 | Format only, compiler only and both produce 400 and the exact affected keys with guidance. A sentinel secret in the definition never appears. Spy on loader and factory to assert zero calls. |
| Valid and malformed inputs | M1 | Default Ossie/native, explicit native and explicit Ossie succeed. Unknown names, malformed YAML and non-mappings follow existing error paths. |
| Selection matrix | M2 | Inline and file models, explicit and implicit single scope, two scopes, blank, case mismatch, unknown, duplicate, empty and missing selection follow §2. Reject a dataset name used as a scope. |
| Isolation | M2 | Resolve A → B → A with the same revision and bytes. A and B have distinct versions, A repeats stably. Cross-scope fields fail in projections, filters and ordering. Never leak names in suggestions. |
| Graph safety | M2 | Reject invalid schema, unsupported selected shapes, invalid keys and cycles. Retain path traversal, file edit, size, LRU and inline precedence coverage. |
| Claim preflight | M3 | Run the truth table below against absent keys and present nulls. Reject invalid syntax, calls, nested access and missing principals. |
| SQL and catalog | M4 | Exact, repeatable PostgreSQL and BigQuery SQL for aggregates, filtered and derived measures, joins, time grains, structured and string filters, order, offset and capped limits. Verify aliases, types, quoted literals, default limits and rejection of fan-out and ambiguous names. |
| Governance | M4 | Reject invalid filters and free-form ordering. Apply role predicates to physical columns. Check access on a restricted joined model even if only referenced in a filter. |

For a principal whose `tenant_id` is absent or null, each row runs with a warm
graph as well as a cold graph.

| Access expression | Expected |
|---|---|
| `user_attributes.tenant_id != 'blocked'` | 403 |
| `not (user_attributes.tenant_id == 'blocked')` | 403 |
| `True or user_attributes.tenant_id in ['public']` | 403 |
| `user_attributes.superuser == False` with `superuser=False` | Allow |
| `not ('blocked' in user_attributes.roles)` with empty roles | Allow |
| `True` without a principal | 403 |

### Integration Tests

| Path | Required evidence |
|---|---|
| Provider and Python API | Legacy YAML fails before lookup. For each of A and B, query the same metric and verify different source tables. Re-execute an allowed request under a null tenant and assert 403 before execution. |
| HTTP catalog | Assert only selected fields, matching model version, role metadata and PBAC redaction. Authorized legacy values return safe 400 responses. Hidden and unrelated malformed slugs return 404. |
| MultiQS | Deny a principal-less child with a secured model. Preserve default and role filters, and status 500 for invalid governance configuration. |
| PostgreSQL | With `QS_SEMANTIC_IT=1` on a disposable database, run the existing row-filter and catalog scenarios. Keep live execution opt-in. |
| Installed distribution | Build a wheel, install without extras and load the vendored schema. Verify catalog and compilation without Sidemantic or ai-parrot. |

### Validation Contract

tests:
- tests/semantic/test_models.py
- tests/semantic/test_loader.py
- tests/semantic/test_filters.py
- tests/semantic/test_governance.py
- tests/semantic/test_dialects.py
- tests/semantic/test_wiring.py
- tests/semantic/test_api.py
- tests/semantic/test_native_compiler.py
- tests/providers/test_semantic_provider.py
- tests/handlers/test_semantic_catalog.py
- tests/integration/test_semantic_postgres.py
markers: none

### Test Data / Fixtures

Use one Ossie 0.1.1 document with top-level names `east` (A) and `west` (B).
Both datasets are named `orders`, with sources `orders_east` and `orders_west`.
Give each an `id` key, a common `order_count` metric and one unique dimension
(`east_region` or `west_region`). This catches accidental selection by dataset
name. Use a separate native graph for model access tests. Alternate a principal
with tenant `public`, an authenticated tenant-less principal and no principal.

## 5. Acceptance Criteria

- [ ] **AC 1** — All three legacy YAML cases return the actionable, sanitized 400
      at intake. Direct factory errors agree. Catalog visibility and other 404s are preserved.
- [ ] **AC 2** — Scope selection, rejection and cache isolation pass the complete §4
      matrix for catalog and compilation. No unselected field or table appears.
- [ ] **AC 3** — Every access truth-table case passes. No cached authorization
      crosses principal boundaries. PBAC and role filters remain conjunctive.
- [ ] **AC 4** — Both dialects pass golden SQL and determinism checks. Provider
      metadata agrees with aliases. No engine path executes SQL or introduces a
      dependency on ai-parrot. All §4 validation files run without engine skips.
- [ ] **AC 5** — Base wheel includes the Ossie schema. The extra, adapter and
      dependency are gone. Ruff rejects Sidemantic imports. The lockfile,
      migration guide, wiki and breaking release note match the implemented API.
      No public symbols, dependencies or files beyond §§3, 6 and 7 are introduced.

## 6. Codebase Contract

### Verified Imports

```python
from ..semantic.compilers import get_compiler  # verified: querysource/providers/semantic.py:17
from ..semantic.loader import get_loader  # verified: querysource/providers/semantic.py:21
from ..semantic.filters import FilterValidator  # verified: querysource/providers/semantic.py:20
from .models import CatalogField, CompilationTarget, CompiledQuery, SemanticModelRef, SemanticQuery  # verified: querysource/semantic/protocol.py:6
```

### Existing Class Signatures

- `SemanticCompiler.compile(self, model, request, target)` and
  `catalog(self, model, target)` — `querysource/semantic/protocol.py:13` and
  `querysource/semantic/protocol.py:18`. See §3 for exact types.
- `ModelLoader.resolve(self, slug, revision, resource)`, `cached(self, key)`
  and `store(self, key, layer)` — `querysource/semantic/loader.py:37`,
  `querysource/semantic/loader.py:101`, `querysource/semantic/loader.py:109`.
- `FilterValidator.render(self, filters)` currently returns strings at
  `querysource/semantic/filters.py:43`. M4 changes this internal return type.

### Integration Points

| Component | Existing boundary | Evidence |
|---|---|---|
| M1 | Parse before factory lookup | `querysource/providers/semantic.py:58`, `querysource/providers/semantic.py:122`, `querysource/semantic/models.py:133` |
| M1 | Catalog visibility precedes parse and generic error mapping | `querysource/handlers/semantic.py:29`, `querysource/handlers/semantic.py:37` |
| M2 | Old cache key and Ossie selector | `querysource/semantic/compilers/sidemantic.py:96`, `querysource/semantic/compilers/sidemantic.py:107` |
| M3 | `user_attributes` adds optional tenant even when null | `querysource/semantic/governance.py:45`, `querysource/auth/principal.py:38` |
| M4 | Governance preflight, merged filters, checksum and aliases | `querysource/providers/semantic.py:125`, `querysource/providers/semantic.py:130`, `querysource/providers/semantic.py:175`, `querysource/providers/semantic.py:180` |
| All | Existing semantic configuration | `querysource/conf.py:584` through `querysource/conf.py:589` |

### Does NOT Exist (Anti-Hallucination)

The four searches in §3 returned no definitions for `SemanticMigrationError`,
`_lower_ossie`, `_check_access` or `NativeCompiler`. Python AST parsing supplies
syntax only. Pydantic literal checks lack the paired migration diagnostic.
JSON Schema validates the document structure, leaving selection to M2.
sqlglot supplies expressions and dialect rendering, leaving semantic resolution
and authorization to QuerySource.

### Edit Sites (Blueprint Anchors)

Verified against: `d4118975`. M1 owns migration tests, M2 loader tests, M3 policy
cases and M4 compiler integration, packaging and documentation. Land the runtime
switch and fixture conversion together to keep the validation contract runnable.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/semantic/__init__.py` | MODIFY | `"""QuerySource semantic layer (FEAT-175). Importing this package never imports sidemantic."""` | `querysource/semantic/__init__.py:1` | 1 |
| `querysource/semantic/models.py` | MODIFY | `class SemanticDefinition(BaseModel):` | `querysource/semantic/models.py:106` | 1 |
| `querysource/semantic/exceptions.py` | MODIFY | `class SemanticResourceError(SemanticError):` | `querysource/semantic/exceptions.py:23` | 1 |
| `querysource/handlers/semantic.py` | MODIFY | `            resource = SemanticResource.from_yaml(model.query_raw)` | `querysource/handlers/semantic.py:36` | 1 |
| `querysource/semantic/loader.py` | MODIFY | `    def resolve(self, slug: str, revision: str, resource: SemanticResource) -> SemanticModelRef:` | `querysource/semantic/loader.py:37` | 1 |
| `querysource/semantic/filters.py` | MODIFY | `    def render(self, filters: list[SemanticFilter \| str]) -> list[str]:` | `querysource/semantic/filters.py:43` | 1 |
| `querysource/semantic/compilers/__init__.py` | MODIFY | `def get_compiler(name: str = "sidemantic") -> SemanticCompiler:` | `querysource/semantic/compilers/__init__.py:7` | 1 |
| `querysource/semantic/compilers/sidemantic.py` | DELETE | `class SidemanticCompiler:` | `querysource/semantic/compilers/sidemantic.py:81` | 1 |
| `pyproject.toml` | MODIFY | `semantic = [` | `pyproject.toml:188` | 1 |
| `uv.lock` | MODIFY | `name = "sidemantic"` | `uv.lock:9673` | 1 |
| `tests/semantic/conftest.py` | MODIFY | `def sidemantic_available():` | `tests/semantic/conftest.py:44` | 1 |
| `tests/semantic/test_models.py` | MODIFY | `def test_error_codes() -> None:` | `tests/semantic/test_models.py:51` | 1 |
| `tests/semantic/test_filters.py` | MODIFY | `def test_filter_string_literal_quoting(validator):` | `tests/semantic/test_filters.py:47` | 1 |
| `tests/semantic/test_loader.py` | MODIFY | `def _res(definition: str \| dict[str, object]) -> SemanticResource:` | `tests/semantic/test_loader.py:13` | 1 |
| `tests/semantic/test_api.py` | MODIFY | `async def test_api_compile_returns_compiled_query(` | `tests/semantic/test_api.py:10` | 1 |
| `tests/semantic/test_sidemantic_compiler.py` | DELETE | `"""Tests for the Sidemantic compile-only compiler adapter (FEAT-175 M4)."""` | `tests/semantic/test_sidemantic_compiler.py:1` | 1 |
| `tests/providers/test_semantic_provider.py` | MODIFY | `pytestmark = pytest.mark.usefixtures("sidemantic_available")` | `tests/providers/test_semantic_provider.py:12` | 1 |
| `tests/handlers/test_semantic_catalog.py` | MODIFY | `from semantic.conftest import fake_evaluator, sidemantic_available  # noqa: F401` | `tests/handlers/test_semantic_catalog.py:5` | 1 |
| `tests/integration/test_semantic_postgres.py` | MODIFY | `sidemantic = pytest.importorskip("sidemantic")` | `tests/integration/test_semantic_postgres.py:21` | 1 |
| `docs/SEMANTIC_LAYER.md` | MODIFY | `# Semantic Layer (FEAT-175)` | `docs/SEMANTIC_LAYER.md:1` | 1 |
| `CHANGES.rst` | MODIFY | `Unreleased` | `CHANGES.rst:1` | 1 |
| `querysource/semantic/graph.py` | CREATE | — | — | — |
| `querysource/semantic/schemas/ossie-0.1.1.schema.json` | CREATE | — | — | — |
| `querysource/semantic/access.py` | CREATE | — | — | — |
| `querysource/semantic/compilers/native.py` | CREATE | — | — | — |
| `tests/semantic/test_native_compiler.py` | CREATE | — | — | — |
| `wiki/users/semantic-models.md` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Port from the MIT sources under ai-parrot's `packages/ai-parrot-semantic/src/parrot/semantic/`.
  Preserve the notice and provenance. Use the public Ossie schema. Do not inspect
  or copy Sidemantic internals. Reuse QuerySource’s own qualification logic.
- Use frozen Pydantic graph models and guard nested containers against mutation.
  Retain `asyncio.to_thread` for loading. Keep SQL construction in the compiler
  with sqlglot nodes and validated physical identifiers.
- Validate structured and string filters against the selected dimensions. Preserve
  the operator/function allowlists, maximum count, subquery rejection and 500
  mapping for invalid governance filters. Keep the existing provider call sites.

### Known Risks / Gotchas

- The upstream loader iterates all models. Selection must precede lowering, even
  when two entries reuse the same dataset name. Test scope isolation on cache hits.
- The upstream planner expects a root. Infer it from resolved aggregate dependencies,
  or the first selected dimension for dimension-only requests. Reject disconnected
  selections, ambiguous plans, mixed measure grains and empty requests with 400.
- Ported qualified aliases and time suffixes differ from provider metadata.
  Keep QuerySource's bare aliases and `__grain` suffix. Reject duplicate output names.
- Remove the obsolete installation message from `SemanticCompilerUnavailable`.
  Preserve the exported type for callers. Retired resources never produce 501.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| sqlglot | >=30.1,<31 | Narrow the existing core range at `pyproject.toml:121` for dialect goldens. |
| jsonschema | >=4.22.0 | Validate Ossie locally using the core dependency at `pyproject.toml:74`. |
| pydantic | >=2,<3 | Validate models with the core dependency at `pyproject.toml:120`. |

Remove the entire `semantic` extra and regenerate `uv.lock` with uv. Use the
existing YAML parser. Add Ruff TID251 to the active rules and ban Sidemantic
imports, including submodules. Keep legacy strings solely for rejection tests,
migration messages and documentation.

## 8. Open Questions

All seven proposal decisions are resolved.

- [x] Reuse strategy — “Portar a querysource”. Preserve MIT attribution.
- [x] Formats — “Solo nativo + Ossie”. Migrate old resources manually.
- [x] Security — “Reimplementar mínimo”. Keep boolean access on each model.
- [x] Published extra — “Quitar ya, estricto”. Retire the extra and compiler name together.
- [x] Dialects — “por ahora foco en bigquery y postgres, el resto en follow up”.
- [x] Deployed usage — “actualmente no usamos capa semántica en querysource, no hay nada que inventariar”.
- [x] Access grammar — option (b), a boolean or whitelisted expression over
      `QSPrincipal.to_userinfo()` plus `tenant_id`. Apply §2 to every referenced claim.

## 9. Design Research Cross-Check

Status: skipped (proposal in review and external reviewer disabled in `sdd/config.json`).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

The prior independent proposal review is recorded separately in the
[review corrections](../proposals/semantic-native-compiler.proposal.md#review-corrections).
AC 1 covers migration, AC 2 covers `issue:e91c2bf78bcb` and AC 3 covers
`issue:0af4a7d8c745`. These are design resolutions. Implementation acceptance
requires the tests in §4.

## 10. Documentation

- **Policy** — required.
- **Pages** — create `wiki/users/semantic-models.md` with one working native
  example, a two-scope Ossie example, access truth table and migration steps.
- **API modules** — document `querysource.semantic.compilers.native` and
  `querysource.semantic.models`.
- Update `docs/SEMANTIC_LAYER.md` and add a breaking entry to `CHANGES.rst`.
  Cover the retired extra, both legacy keys, aggregate `sql` to `column`
  conversion, derived metrics, scope rules, denial behavior and verified dialects.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | QuerySource maintainers | Initial specification with all three proposal corrections. |
