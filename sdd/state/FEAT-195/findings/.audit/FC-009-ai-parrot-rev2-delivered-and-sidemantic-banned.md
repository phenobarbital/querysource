---
id: FC-009
query_id: Q009
type: read
intent: "What did ai-parrot decide in rev2 and what is the delivery state of FEAT-704 / FEAT-738?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-009 — ai-parrot rev2 is delivered: FEAT-704 index shows 26/26 tasks done (completed 2026-10-26), sidemantic banned by lint

## Summary

The rev2 proposal (`status: review`, 2026-10-25) records the owner decision of 2026-10-21: sidemantic discarded entirely ("ni dependencia, ni referencia de código"), a clean-room rule (sidemantic code is never opened or ported; only public Cube / dbt MetricFlow / Ossie specs inform the schema), one own compiler Pydantic → IR → sqlglot, SemaFlow (MIT) as attributed source only for a later Rust/PyO3 phase, BSL/Ibis reserved for a later joins phase. The spec was amended in place (rev 0.3/0.4, status approved, target 1.3.0) and the task index on `dev` now reports `completed_at: 2026-10-26` with all 26 tasks `done`, including "Clean-room model loader" (TASK-4467), "Native single-table compiler" (TASK-4468) and "Join-grain safety, filtered and derived metrics" (TASK-4706). `ruff.toml` bans `import sidemantic` repo-wide. Rev2 replaced sidemantic parity tests with per-dialect golden SQL (postgres, bigquery, duckdb), a DuckDB execution oracle and a cross-process determinism check, and pins sqlglot narrowly (`>=30.1,<31`). FEAT-738 is unrelated to the compiler: it delivered the old M12 (authorizing/datasets handler fixes, PR #1801).

## Citations

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 41-47
  symbol: §0 Origin (decision 2026-10-21)
  excerpt: |
    > - **sidemantic queda descartado** del todo: ni dependencia, ni referencia de código. [...]
    > - **Implementación propia** [...]: un único compilador Pydantic → IR → sqlglot con gramática cerrada [...]
    > - **SemaFlow (MIT)** es la fuente de código derivado, con acreditación, cuando el compilador pase a Rust/PyO3

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 95-98
  symbol: §2.2 Constraints
  excerpt: |
    - **Clean-room rule.** sidemantic's code is never opened or ported; only its public documentation and the Cube / dbt MetricFlow / Ossie formats ...
    - **Determinism contract.** Byte-identical SQL per (model digest, canonical query, dialect) ... narrow sqlglot pin ... per-dialect golden SQL

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 144-151
  symbol: §3 Non-Goals
  excerpt: |
    - Ibis / BSL — no dependency in rev2; a joins phase is a later spec.
    - Symmetric aggregates, cumulative / time-comparison / cohort metrics — were sidemantic-only in v1 and stay out.

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 197-214
  symbol: §5 Open Questions
  excerpt: |
    - [x] **U4 — v1 join scope** — *Resolved (owner, 2026-10-25)*: keep the branch's declared one-to-many joins with fan-out rejection in v1.
    - [ ] **U3 — Rust phase: own FEAT now or after the Python compiler ships?** — *Owner*: Jesus

- path: `../ai-parrot/sdd/tasks/index/semantic-layer.json`
  lines: 1-1
  symbol: index header / task statuses
  excerpt: |
    'feature_id': 'FEAT-704', 'completed_at': '2026-10-26T23:34:06+00:00'   # 26 tasks, all status 'done'
    TASK-4467 done | Clean-room model loader, graph scoping and fixtures (M4b)
    TASK-4468 done | Native single-table compiler and async compile entry (M5a)
    TASK-4706 done | Join-grain safety, filtered and derived metrics (M5b)

- path: `../ai-parrot/sdd/specs/semantic-layer.spec.md`
  lines: 10-20
  symbol: spec header
  excerpt: |
    **Feature ID**: FEAT-704
    **Date**: 2026-10-19 (rev 0.4: 2026-10-25)
    **Status**: approved; rev 0.4 incorporates the requested specification-review fixes
    **Rev 0.3 source**: `sdd/proposals/semantic-layer-rev2.proposal.md` — supersedes the sidemantic-core design below

- path: `../ai-parrot/ruff.toml`
  lines: 136-136
  symbol: TID251 banned-api
  excerpt: |
    "sidemantic".msg          = "Removed dependency: do not import sidemantic anywhere."

## Notes

- The clean-room rule matters for QuerySource: its current adapter was written against sidemantic's API (the FEAT-175 spec cites `sidemantic/loaders.py:693,231`), and the documented model format is "sidemantic native YAML". Whether keeping that *file format* compatible is acceptable under the same rule is an owner decision; ai-parrot chose its own format instead.
- The Rust phase (SemaFlow-derived) is still an open question there (U3); nothing Rust exists for the semantic compiler on dev.
