---
id: FEAT-195
title: Replace AGPL sidemantic with a native sqlglot compiler ported from ai-parrot and remove the semantic extra
slug: semantic-native-compiler
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-30
  summary_oneline: Replace AGPL sidemantic in the semantic layer with an own sqlglot compiler and drop the extra
overall_confidence: medium
base_branch: dev
projects: [querysource]
tags: [semantic-layer, licensing, sqlglot, sidemantic-removal, ossie, ai-parrot-alignment]
research_state: sdd/state/FEAT-195/
created: 2026-12-30
updated: 2026-12-30
---

# FEAT-195 — Replace AGPL sidemantic with a native sqlglot compiler and remove the `semantic` extra

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-195/`](../state/FEAT-195/)

---

## 0. Origin

The full source is at `sdd/state/FEAT-195/source.md`.

> Reemplazar sidemantic (AGPL-3.0) en el semantic layer de QuerySource (FEAT-175) por un
> compilador sqlglot propio detrás del SemanticCompiler Protocol existente, y eliminar el extra
> `semantic = ["sidemantic[ossie]..."]` de pyproject.toml. Motivo: licencia AGPL-3.0 incompatible
> con ai-parrot; ai-parrot ya descartó sidemantic el 2026-10-21 (FEAT-704 rev2, regla clean-room,
> compilador sqlglot propio como único motor […]). OBLIGATORIO: leer el estado actual del repo
> hermano ../ai-parrot […] para alinear el diseño y evaluar reutilización en lugar de
> reimplementar. […] sidemantic ya está publicado como extra en 5.2.6–5.4.0, así que hay que
> considerar la ruta de migración/deprecación.

**Initial signals** (extracted, not interpreted):
- Verbs: "reemplazar", "eliminar" → removal of a dependency plus a replacement engine.
- Named entities: sidemantic, `SemanticCompiler` Protocol, `semantic` extra, ai-parrot FEAT-704 rev2, Ossie.
- Components / labels: `querysource/semantic/`, `pyproject.toml`, `docs/SEMANTIC_LAYER.md`.
- Acceptance criteria provided: no.

**Correction to the source text**: FEAT-738 in ai-parrot is `handlers-datasets-fixes`, not the
native compiler. The native compiler was delivered by FEAT-704 rev2 itself (F005, F006).

---

## 1. Synthesis Summary

QuerySource ships sidemantic (AGPL-3.0) as the optional extra in `pyproject.toml`, and
`querysource/semantic/compilers/sidemantic.py` is the only module that imports it. That module
delegates three things: parsing the model document, generating the SQL and evaluating `security:`
blocks. Everything else in the semantic layer is already our code. ai-parrot dropped sidemantic on
2026-10-21 under a clean-room rule and now ships an MIT native sqlglot compiler in
`../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`; QuerySource
cannot depend on that package (dependency cycle), so the proposal is to port its compile core
behind the existing `SemanticCompiler` Protocol. By owner decision the model formats become
`native` and `ossie` only, `security:` is reimplemented as a minimal boolean evaluator, and the
extra and the `sidemantic` compiler name are removed strictly in the next minor release.

---

## 2. Codebase Findings

> All entries are grounded in the findings at `sdd/state/FEAT-195/findings/`. Paths that start
> with `../ai-parrot/` are in the sibling checkout, read on its local `dev` (3 sdd-only commits
> ahead of `origin/dev`). `AP:` abbreviates
> `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/`.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `querysource/semantic/compilers/sidemantic.py` | `SidemanticCompiler` | 81-310 | the only module importing sidemantic; to be deleted | F001 |
| 2 | `querysource/semantic/compilers/sidemantic.py` | `SidemanticCompiler.compile` | 224-282 | SQL generation delegated to sidemantic | F001 |
| 3 | `querysource/semantic/compilers/sidemantic.py` | `SidemanticCompiler.qualify` | 125-222 | own name, grain, order and limit logic to carry over | F001 |
| 4 | `querysource/semantic/compilers/sidemantic.py` | `SidemanticCompiler.catalog` | 284-310 | catalog listing read from the sidemantic layer | F001 |
| 5 | `querysource/semantic/compilers/__init__.py` | `get_compiler` | 7-27 | engine factory; accepts only `"sidemantic"` | F001, F010 |
| 6 | `querysource/semantic/protocol.py` | `SemanticCompiler` | 9-19 | engine-neutral contract the native compiler implements | F001 |
| 7 | `querysource/semantic/models.py` | `SemanticDefinition` | 106-113 | public Literals `format` and `compiler` that name sidemantic | F001 |
| 8 | `querysource/semantic/models.py` | `SemanticModelRef` | 144-177 | path-shaped model reference built for sidemantic's file loader | F001 |
| 9 | `querysource/semantic/exceptions.py` | `SemanticCompilerUnavailable` | 35-57 | 501 telling callers to install `querysource[semantic]` | F001 |
| 10 | `querysource/semantic/loader.py` | `_SUFFIX` | 20-21 | suffix map kept for sidemantic's file-name detection | F002 |
| 11 | `querysource/semantic/loader.py` | `ModelLoader.resolve` | 37-72 | path guard, size cap, hash, temp-file materialisation | F002 |
| 12 | `querysource/semantic/loader.py` | `ModelLoader.cached` | 101-115 | LRU of opaque compiled layers | F002 |
| 13 | `querysource/semantic/filters.py` | `FilterValidator.render` | 43-50 | renders filters to SQL strings that sidemantic re-parses | F002 |
| 14 | `querysource/semantic/governance.py` | `governance_filters` | 179-192 | role row filters; no sidemantic dependency | F002 |
| 15 | `querysource/providers/semantic.py` | `get_compiler` call in the provider | 115-124 | compile call site | F010 |
| 16 | `querysource/handlers/semantic.py` | `SemanticCatalog.catalog` | 24-96 | catalog call site | F001 |
| 17 | `pyproject.toml` | `semantic` (optional-dependencies) | 188-191 | the AGPL extra | F001, F008 |
| 18 | `pyproject.toml` | `dependencies` | 74-121 | sqlglot, jsonschema and pydantic are already core | F001, F007 |
| 19 | `tests/semantic/conftest.py` | `sidemantic_available` | 43-46 | skip fixture used by seven test modules | F001 |
| 20 | `tests/semantic/test_sidemantic_compiler.py` | `MODEL_YAML` | 17-61 | sidemantic-format fixtures pinning current behaviour | F003 |
| 21 | `docs/SEMANTIC_LAYER.md` | License note | 189-193 | AGPL note and sidemantic-native format documentation | F004 |
| 22 | `sdd/specs/semantic-layer.spec.md` | Open Questions (AGPL) | 1082 | the FEAT-175 approval this proposal reverses | F004 |
| 23 | `AP:engines/native.py` | `NativeCompiler.compile` | 72-157 | MIT sqlglot AST compiler to port | F005 |
| 24 | `AP:model.py` | `SemanticModel` | 64-150 | frozen typed model graph to port | F005 |
| 25 | `AP:loader.py` | `SemanticModelLoader._models_from_documents` | 163-250 | own-format and Ossie lowering to port, minus the policy side-file | F005 |
| 26 | `AP:ossie.py` | `validate_ossie_document` | 14-55 | Ossie 0.1.1 validation against a vendored schema | F005 |
| 27 | `AP:policy.py` | imports | 12-19 | the single hook into ai-parrot core; not portable | F005 |
| 28 | `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md` | §0 Origin (decision 2026-10-21) | 41-47 | the decision and clean-room rule to align with | F006, F009 |
| 29 | `../ai-parrot/ruff.toml` | TID251 banned-api | 136 | lint ban on importing sidemantic, to mirror here | F006 |

### 2.2 Constraints Discovered

- **Clean-room rule.** ai-parrot never opens or ports sidemantic source; schemas come from public
  specs. *Implication*: the replacement is specified from our own docs, the public Ossie spec and
  ai-parrot's MIT code. Our own adapter is our glue and may be read. *Evidence*: F006, F009
- **No package dependency on `ai-parrot-semantic`.** ai-parrot requires `querysource>=5.3.0` and
  `ai-parrot-semantic` requires `ai-parrot`. *Implication*: reuse is a source port that keeps the
  MIT notice (QuerySource is BSD-3-Clause). *Evidence*: F007, F005
- **The Protocol stays as is.** The provider and the catalog handler only know
  `get_compiler(...).compile/catalog`. *Implication*: the native engine must satisfy
  `compile(model, request, target)` and `catalog(model, target)`. The catalog handler needs
  one additional error mapping for legacy resources (§3).
  *Evidence*: F001, F010
- **The request contract differs from ai-parrot's.** QuerySource keeps bare-name qualification,
  `time_grain`, `__grain` suffixes, SQL-string filters and `"field desc"` ordering.
  *Implication*: the port needs a translation layer, not ai-parrot's `SemanticQuery`.
  *Evidence*: F001, F005
- **The policy side-file is not portable.** ai-parrot's loader requires `<model>.policy.yaml` and
  imports `parrot.auth.RlsRule`. *Implication*: QuerySource keeps its own PBAC and `row_filters`
  and ports the loader without `policy.py`. *Evidence*: F005, F002
- **Dialect coverage is wider here.** Docs promise postgres, bigquery, mysql, tsql, oracle, sqlite
  and ansi; ai-parrot's golden tests cover postgres, bigquery and duckdb, and filtered measures use
  `FILTER (WHERE …)` only on duckdb/postgres. *Implication*: new golden SQL is needed for the
  other dialects. *Evidence*: F004, F005
- **Determinism.** ai-parrot pins sqlglot `>=30.1,<31` for byte-stable golden SQL; QuerySource's
  core pin has no upper bound. *Implication*: tighten the core pin with the golden tests.
  *Evidence*: F007, F009
- **Existing tests cannot guard the swap.** Every compiler-level test is skipped when sidemantic is
  not installed (it is not, in the repo `.venv`) and asserts substrings on single-table postgres
  models. *Implication*: the new suite must be written, not adapted. *Evidence*: F001, F003

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched files |
|--------|------|---------|---------------|
| `b03e51db` | 2026-10-15 | feat(semantic-layer): TASK-898 — engine-committed coder deliverable | `pyproject.toml` (adds the `semantic` extra) |
| `89de05b1` | 2026-10-15 | feat(semantic-layer): TASK-903 — Sidemantic compiler (compile-only adapter) | `querysource/semantic/compilers/sidemantic.py` |
| `87f6f34b` | 2026-10-15 | fix(semantic-layer): resolve all FEAT-175 review findings | `querysource/semantic/` |

The extra first shipped in **5.2.6 (2026-11-02)** and is in 5.3.0, 5.3.1, 5.3.2 and 5.4.0. That is
after ai-parrot's decision of 2026-10-21. `CHANGES.rst` never announced the semantic layer or the
extra (F008, F010).

---

## 3. Probable Scope

### What's New

- **`querysource/semantic/compilers/native.py` — `NativeCompiler`** — sqlglot AST compiler that
  implements the `SemanticCompiler` Protocol, ported from ai-parrot's MIT engine and adapted to
  QuerySource's request contract. *If not built*: the semantic layer has no engine once sidemantic
  is removed.
- **`querysource/semantic/graph.py` — typed model graph and document lowering** — parses
  `format: native` and Ossie 0.1.1 documents into a frozen pydantic graph and validates Ossie
  against a vendored schema. Apply `semantic.scope` before lowering as specified below.
  *If not built*: models cannot be parsed or validated without
  sidemantic's loader.
- **Minimal `security.access` evaluator** — evaluates a boolean access expression against
  `user_attributes`, fail-closed, with no template engine. *If not built*: models that restrict
  access would be served unrestricted or rejected outright (the owner chose to keep the capability).
  Grammar: see §5.
- **Golden SQL tests for postgres and bigquery** — pin compiled SQL on the two dialects in scope
  (owner decision). *If not built*: nothing guards SQL correctness, because the current tests are
  skipped and assert substrings only.

### What Changes

- **`querysource/semantic/compilers/__init__.py`::`get_compiler`** — defaults to and accepts only
  `"native"`; `"sidemantic"` raises a clear migration error. *Evidence*: F001, F010
- **`querysource/semantic/compilers/sidemantic.py`** — deleted. *Evidence*: F001
- **`querysource/semantic/models.py`::`SemanticDefinition`** — `format: Literal["native", "ossie"]`,
  `compiler: Literal["native"]`. Detect retired keys' values in `SemanticResource.from_yaml`
  before literal validation. `SemanticModelRef` no longer needs a file path. *Evidence*: F001
- **`querysource/semantic/loader.py`** — drop the suffix map and the temp-file materialisation;
  cache only the selected graph, with scope in the cache identity. *Evidence*: F002
- **`querysource/semantic/filters.py`::`FilterValidator.render`** — hand sqlglot expressions to the
  compiler instead of strings to re-parse. *Evidence*: F002
- **`querysource/semantic/exceptions.py`::`SemanticCompilerUnavailable`** — remove the
  install-the-extra text; add the migration error. *Evidence*: F001
- **`pyproject.toml`** — remove the `semantic` extra, pin sqlglot `>=30.1,<31` in core, ban
  `sidemantic` imports in lint; refresh `uv.lock`. *Evidence*: F001, F006, F007
- **`tests/semantic/`** and the other six test modules — fixtures rewritten in the native format,
  the `sidemantic_available` skip removed, golden SQL added. *Evidence*: F001, F003
- **`docs/SEMANTIC_LAYER.md`** — document the native format, the minimal `security:` and the
  migration note; state that only postgres and bigquery are verified; remove the AGPL note; add a
  `CHANGES.rst` entry flagged as breaking.
  *Evidence*: F004, F010

### What's Untouched (Non-Goals)

- `SemanticCompiler` Protocol signatures.
- PBAC and role `row_filters` governance.
- Provider, Python API and catalog compiler calls. The catalog handler maps migration errors separately.
- Deferred: Rust/SemaFlow engine — justified only if compile time becomes a measured bottleneck.
- Deferred: a shared package below both repos — justified once the two copies diverge or a third
  consumer appears.
- Deferred: golden SQL and support statement for mysql, tsql, oracle, sqlite and ansi — follow-up
  feature (owner decision); until then the docs list them as not verified.
- Deferred: a `format: sidemantic` → `format: native` converter — the owner confirmed QuerySource
  has no semantic slugs in use, so a short migration note in the docs is enough; justified only if
  an external user of the published extra asks for it.
- Deferred: Ossie 0.2 profile and Ossie relationships — justified when a deployment needs them.

### Review corrections

1. **Ossie scope** (`issue:e91c2bf78bcb`). Validate Ossie 0.1.1, then match the supplied
   `semantic.scope` exactly against `semantic_model[].name`. Omitted or null scope requires
   a single model. Blank, unknown, duplicate or ambiguous selections return 400. Only the
   selected entry contributes fields to catalog, qualification, filters and SQL. Include the
   selected scope in the graph cache key and model version. Test alternating two scopes
   over identical bytes and revision, including attempts to use the other scope's fields.
2. **Null claims** (`issue:0af4a7d8c745`). Validate the entire access expression and resolve
   all referenced attributes before evaluating any boolean operator. An absent key or a
   value of `None` denies with 403 even under `!=`, `not` or a short-circuited `or`.
   Preserve `False` and empty role lists. An unreferenced null tenant does not deny access.
   Evaluate per request, including graph cache hits.
3. **Legacy YAML**. After safe parsing, inspect both `semantic.format` and
   `semantic.compiler` for `sidemantic` before Pydantic literal checks. Raise a dedicated
   `SemanticMigrationError` (400) with the affected keys and their replacements. For a
   visible, authorized slug, catch it before the catalog's generic 404 handler. Keep
   existing visibility checks and other malformed-resource responses. Test both keys
   separately and together, with no model or compiler access and no raw YAML in errors.

### Patterns to Follow

- Build the query as a sqlglot AST and render once with `select.sql(dialect=...)`; never
  concatenate SQL. *Evidence*: F005
- Keep the engine behind the lazy `get_compiler` factory so importing `querysource.semantic` stays
  cheap. *Evidence*: F001
- Replace parity tests with per-dialect golden SQL plus a determinism check, as rev2 did.
  *Evidence*: F006
- Keep the MIT copyright notice in every ported file. *Evidence*: F005, F007

### Integration Risks

- **Breaking change for stored slugs**: `format: sidemantic` and `compiler: sidemantic` stop
  working by decision. The owner confirmed QuerySource has no semantic slugs in use, so the only
  exposure is an external user of the extra published in 5.2.6–5.4.0; mitigate with a precise
  error message and a breaking-change note. *Evidence*: F003, F004
- **Metric key trap**: in the old format `sql` is the aggregated column, in ai-parrot's format
  `sql` is a derived expression over metrics. The migration note must call this out.
  *Evidence*: F005
- **`security:` is new security surface**: an own expression evaluator must be specified tightly
  and fail closed; the MultiQS remote-executor note in the docs depends on it. *Evidence*: F004
- **Dialects without golden SQL**: mysql, tsql, oracle, sqlite and ansi stay unverified until the
  follow-up; the docs must say so instead of promising them. *Evidence*: F004, F005
- **Two copies of the engine**: the port can drift from ai-parrot's. Mitigate by recording the
  source commit (`0e916003e8`) in the ported files. *Evidence*: F005

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | sidemantic is imported by exactly one module and delegates model parsing, SQL generation and `security:` evaluation | F001 | high | read directly; grep finds no other import site |
| C2 | Provider and catalog handler reach the engine only through `get_compiler` | F001, F010 | high | grep of all call sites |
| C3 | Removing sidemantic leaves the `semantic` extra empty | F001 | high | read of `pyproject.toml` |
| C4 | The extra first shipped in 5.2.6 and is in every release up to 5.4.0; `CHANGES.rst` never announced it | F008, F010 | high | `git tag --contains` plus grep |
| C5 | ai-parrot dev ships an MIT, sidemantic-free native compiler whose compile core imports only stdlib, pydantic, pyyaml, jsonschema and sqlglot | F005, F006 | high | checked on disk by two research lanes |
| C6 | QuerySource cannot depend on `ai-parrot-semantic` without a cycle | F007 | high | read of three `pyproject.toml` files |
| C7 | The ported core adapts to QuerySource's request contract with a moderate translation layer | F001, F005 | medium | both contracts read; no prototype built |
| C8 | The ported AST compiles correctly on postgres and bigquery, the two dialects in scope | F004, F005 | medium | ai-parrot has golden SQL for both; the QuerySource translation layer is not built yet |
| C9 | Dropping `format: sidemantic` breaks no QuerySource deployment | F003, F004 | high | owner statement (2026-12-30): the semantic layer is not in use; the repo cannot confirm it |
| C10 | A minimal boolean `access` evaluator can replace sidemantic `security:` | F003, F004 | medium | grammar fixed by the owner (option b); the evaluator is not built yet |

Distribution: **7** high, **3** medium, **0** low.

mysql, tsql, oracle, sqlite and ansi are out of scope and carry no claim here.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **How do we reuse ai-parrot's native compiler?** — *Resolved*: "Portar a querysource" — copy
  the MIT compile core with attribution into `querysource/semantic` and adapt it to
  `compile(model, request, target)`. *Resolves claims*: C7
- [x] **Which model formats does QuerySource accept after the removal?** — *Resolved*: "Solo nativo
  + Ossie" — `format: sidemantic` stops compiling; slugs are migrated by hand with a guide or
  conversion script. *Resolves claims*: C9 (direction)
- [x] **What happens to `security:` blocks?** — *Resolved*: "Reimplementar mínimo" — an own
  evaluator of a boolean `access` against `user_attributes`, without full Jinja.
  *Resolves claims*: C10 (direction)
- [x] **How is the published extra retired?** — *Resolved*: "Quitar ya, estricto" — sidemantic and
  the extra are removed; `compiler: sidemantic` becomes an error that forces a slug edit.
  *Resolves claims*: C4

- [x] **Which dialects must have golden SQL before release?** — *Resolved*: "por ahora foco en
  bigquery y postgres, el resto en follow up". *Resolves claims*: C8
- [x] **Do deployed slugs use joins, derived metrics or Jinja in `security:` today?** —
  *Resolved*: "actualmente no usamos capa semántica en querysource, no hay nada que inventariar".
  *Resolves claims*: C9
- [x] **Which expression grammar does the minimal `access` evaluator accept, and where does
  `security:` live in the native format?** — *Resolved*: option (b), approved by the owner.
  `security:` stays inside each model with one `access` key, as today. `access` is a bool or an
  expression made of boolean literals, `==` / `!=` comparisons on `user_attributes`, `in` with
  lists, and `and` / `or` / `not`; no calls, no templates, no nested attribute access. It is
  evaluated with Python `ast` over a whitelist of nodes. A model with `security:` and no
  principal is 403. An invalid expression or any referenced missing or null attribute
  denies (403) before boolean evaluation, as detailed in §3.
  `user_attributes` stays `QSPrincipal.to_userinfo()` plus `tenant_id`. *Resolves claims*: C10

### Unresolved (defer to spec / implementation)

None.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-195`** — *Rationale*: localization is high-confidence and the four architectural
forks, the dialect scope, the deployed-usage question and the `access` grammar were decided by
the owner; no open question is left.

### Alternatives

- **`/sdd-brainstorm FEAT-195`** — only if the port route is reopened (shared package or
  from-scratch compiler).

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-195/state.json` |
| Source (raw) | `sdd/state/FEAT-195/source.md` |
| Research plan | `sdd/state/FEAT-195/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-195/findings/F001-*.md` … `F010-*.md` |
| Lane originals | `sdd/state/FEAT-195/findings/.audit/` |
| Synthesis (JSON) | `sdd/state/FEAT-195/synthesis.json` |

**Budget consumed** (profile `default`):
- Files read: 29 / 40
- Grep calls: 8 / 25
- Git calls: 10 / 10 (exhausted: the commits that created ai-parrot's rev2 proposal and
  `engines/native.py` were not isolated; their dates come from the proposal frontmatter and the
  task index)
- Wall time: about 240 s of parallel research / 300 s
- Truncated: **no** (no planned query was skipped)

**How the research ran**: three parallel lanes (codebase, git, wiki) produced 15 findings, merged
to 9 by shared citation; F010 was added afterwards to confirm the provider call sites. All 84
citations were probed inline (path exists, line range inside the file): none stale. The plan gate
was not shown separately; four owner decisions were taken after the synthesis summary and two more (dialect scope, no deployed usage) after the first draft. The
optional expert consult was skipped because the request had no source document.

**Mode determination**: `auto` → `enrichment` (replace and remove a dependency; no defect reported).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md` |
| Plan prompt | `sdd/templates/research_plan.prompt.md` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code, with owner decisions by Jesus Lara on 2026-12-30 |
