---
id: FG-002
query_id: Q012
type: git_log
intent: "Current status of ai-parrot: what landed on dev for the semantic layer, which branches are open"
executed_at: 2026-12-30T00:06:43Z
duration_ms: 0
parent_id: null
depth: 0
---

# FG-002 — ai-parrot dev already ships a sidemantic-free, MIT `ai-parrot-semantic` with a native sqlglot compiler

## Summary

On ai-parrot's local `dev` (3 sdd-only commits ahead of `origin/dev`, none touching the semantic package) `packages/ai-parrot-semantic` is landed and released (v2.2.0 2026-12-02 … v3.1.3 2026-12-23). It contains `engines/native.py` ("Sole native SQL AST compiler", 541 lines, `class NativeCompiler`), `ossie.py`, `loader.py`, a `governance/` package (pbac, rls, masking, guard, lineage, pipeline) and a vendored `schemas/ossie-0.1.1.schema.json`. Its `pyproject.toml` declares `license = "MIT"` and depends on `ai-parrot`, `sqlglot>=30.1,<31`, `jsonschema>=4.20`, `pyyaml>=6` — no sidemantic. The FEAT-704 task index shows 26/26 tasks done (spec revision 0.4, completed 2026-10-26). Later work built on it: FEAT-713 accounting metrics (2026-11-12), FEAT-769 example, FEAT-880 DatasetManager source, FEAT-1049 semantic data access (2026-12-19/20).

## Citations

- path: `../ai-parrot/packages/ai-parrot-semantic/pyproject.toml`
  lines: 6-15
  excerpt: |
    name = "ai-parrot-semantic"
    license = "MIT"
    dependencies = ["ai-parrot", "sqlglot>=30.1,<31", "jsonschema>=4.20", "pyyaml>=6"]
    duckdb = ["duckdb>=1.0"]
- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 1-20
  symbol: `NativeCompiler`
  excerpt: |
    """Sole native SQL AST compiler; no warehouse connection or engine dispatch."""
    from sqlglot import exp
    from ..loader import LoadedModel
    from ..model import Metric, Relationship, SemanticModel
    from ..models import CompiledQuery, FilterGroup, FilterLeaf, Grain, SemanticQuery
    NATIVE_AGGREGATIONS = ("sum", "count", "count_distinct", "avg", "min", "max")
    _FILTER_DIALECTS = frozenset({"duckdb", "postgres"})
- path: `../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/ossie.py` (55 lines), `loader.py`, `governance/rls.py`, `governance/pbac.py`, `schemas/ossie-0.1.1.schema.json` — present on dev (tree listing)
- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 1-15
  excerpt: |
    id: FEAT-704
    revision: 2
    title: "Semantic layer rev2 — native sqlglot compiler as the only engine, sidemantic (AGPL-3.0) removed, SemaFlow (MIT) staged for the Rust phase, BSL reserved for joins"
    status: review
    fetched_at: 2026-10-25
- path: `../ai-parrot/sdd/tasks/index/semantic-layer.json`
  excerpt: |
    feature_id FEAT-704, spec_revision 0.4, created_at 2026-10-19, completed_at 2026-10-26T23:34:06, 26 tasks, all status done
- branches (ai-parrot):
  - `origin/feat-FEAT-704-semantic-layer` — 2026-10-27 — `93e84914db` sdd: FEAT-704 — leave ledger events.jsonl identical to dev
  - `origin/fix-feat-704-ci-registration` — 2026-10-27 — `b51b372ac3` register ai-parrot-semantic in CI
  - `origin/fix-semantic-packaging-test` — 2026-10-28 — `07adb66f01`
  - `origin/ci/release-semantic` — 2026-10-29 — `27c86d1f53` ci(release): build and publish ai-parrot-semantic
  - `origin/feat-FEAT-769-semantic-layer-example` — 2026-10-30 — `8383b43dc9`
  - `origin/feat-FEAT-880-datasetmanager-semantic-source` — 2026-11-12 — `3260e17911`
  - `origin/feat-FEAT-1049-semantic-data-access-integration` — 2026-12-20 — `c7103d2195` (plus 24 local per-task sub-branches dated 2026-12-19)
  - `origin/feat-FEAT-738-handlers-datasets-fixes` — 2026-10-24 — `34e818d8f8` (NOT a semantic branch)
- commits on dev touching `packages/ai-parrot-semantic` (newest first): `d7c4dcc3c2` 2026-12-23 release v3.1.3 · `94465b06fb` 2026-12-20 release v3.1.0 · `e4d6122ba8` 2026-12-20 FEAT-1063 TASK-6690 · `4dd651cb04` 2026-12-19 TASK-6610 verify credential targets and final SQL at dispatch · `40c982cca3` 2026-12-19 TASK-6609 authorize governed plans · `504ee4414c` 2026-12-11 release v3.0.0 · `8541220e53` 2026-12-07 release v2.3.0 · `f9f6709983` 2026-12-02 release v2.2.0 · `8e2c881562` 2026-11-12 FEAT-713 accounting metrics docs

## Notes

- **FEAT-738 in ai-parrot is `handlers-datasets-fixes`, not a semantic feature.** The source text and the wiki memory say "FEAT-704 M12 is superseded by FEAT-738"; that is consistent with a dataset-handler follow-up, not with "FEAT-738 = native compiler". The native compiler is FEAT-704 itself (rev2 / spec 0.4).
- The native compiler has **landed**: `engines/native.py` is on dev and published; there is no open branch still carrying it.
- The native engine's filter dialect set is only `duckdb` and `postgres`, and aggregations are sum/count/count_distinct/avg/min/max — narrower than what sidemantic offers; coverage versus QuerySource's dialect registry needs checking.
- The package hard-depends on `ai-parrot`, so QuerySource cannot simply add it as a dependency without pulling ai-parrot in; reuse would mean porting the MIT code or extracting it.
- Git budget ran out (10/10) before isolating the exact commits that created the rev2 proposal and `engines/native.py`; dates above come from the proposal frontmatter (2026-10-25) and the task index (completed 2026-10-26), not from `git log` on those two files.
- [cross-lane: type=read, intent=read ../ai-parrot/packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py, ossie.py, loader.py and governance/rls.py in full to judge portability into querysource/semantic/compilers]
- [cross-lane: type=grep, intent=which dialects does querysource/semantic/dialects.py register versus the native engine's duckdb/postgres filter dialects]
- [cross-lane: type=grep, intent=does ai-parrot depend on querysource or the reverse (dependency direction decides whether a shared package is possible)]
