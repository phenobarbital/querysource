---
id: FW-001
query_id: Q013
type: wiki_query
intent: "Saved decisions and memories about the semantic layer licence (both planes)"
executed_at: 2026-12-30T00:07:42Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-001 — ai-parrot dropped sidemantic under a clean-room rule; QuerySource holds no matching decision

## Summary

The parrot plane holds a saved decision (`parrot::mem-761faa7a6570`, score 0.80) and the rev2 proposal (`parrot::file:sdd/proposals/semantic-layer-rev2.proposal.md`, score 0.60–0.78): sidemantic (AGPL-3.0) was discarded on 2026-10-21, "ni dependencia, ni referencia de código"; the only engine is an own Pydantic → IR → sqlglot compiler; SemaFlow (MIT) is the attributed source for a later Rust/PyO3 phase; BSL/Ibis is reserved for a joins phase. The clean-room rule says sidemantic's code is never opened or ported — schemas come from the public Cube, dbt MetricFlow and Apache Ossie specs. The querysource plane has no decision or memory on the licence: the only hits are the FEAT-175 brainstorm and TASK-908 (docs + licence note), which record the opposite choice (sidemantic as an approved optional extra).

## Citations

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: 1-60 (frontmatter, §0 Origin, §1)
  symbol: `FEAT-704 rev2`
  wiki: `parrot::file:sdd/proposals/semantic-layer-rev2.proposal.md` (score 0.78)
  excerpt: |
    > - **sidemantic queda descartado** del todo: ni dependencia, ni referencia de código. [...]
    > - **Implementación propia** [...]: un único compilador Pydantic → IR → sqlglot con gramática cerrada [...]
    > - **SemaFlow (MIT)** es la fuente de código derivado, con acreditación, cuando el compilador pase a Rust/PyO3

- path: `../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md`
  lines: §2.2 Constraints Discovered
  symbol: `Clean-room rule`
  excerpt: |
    sidemantic's code is never opened or ported; only its public documentation and the
    Cube / dbt MetricFlow / Ossie formats, read from their original specs, inform the typed model schema.

- path: wiki memory `parrot::mem-761faa7a6570`
  symbol: `FEAT-704 rev2: sidemantic out, feature branch salvage-only`
  wiki: score 0.80, category decision
  excerpt: |
    sidemantic (AGPL-3.0) discarded 2026-10-21 (clean-room rule; own sqlglot compiler is the only engine;
    SemaFlow MIT for the Rust phase; BSL/Ibis only for a later joins phase ...)

- path: `sdd/proposals/semantic-layer.brainstorm.md`
  symbol: `Brainstorm: Querysource Semantic Layer (Ossie models compiled by Sidemantic)`
  wiki: `querysource::file:sdd/proposals/semantic-layer.brainstorm.md` (score 0.71)

- path: `sdd/tasks/completed/TASK-908-semantic-docs-integration.md`
  symbol: `TASK-908`
  wiki: `querysource::file:sdd/tasks/completed/TASK-908-semantic-docs-integration.md` (score 1.00)

## Notes

- Other rev2 constraints that carry over: determinism contract (byte-identical SQL per model digest + query + dialect, narrow sqlglot pin `>=30.1,<31`, per-dialect golden SQL replacing sidemantic parity tests); "sin joins en v1" in the decision block vs. joins later delivered (see FW-003).
- The clean-room rule matters here: a QuerySource replacement must not be written by reading `sidemantic` sources; the existing adapter `querysource/semantic/compilers/sidemantic.py` is our own glue and can be read, but the semantics it delegates must be re-specified from public format docs.
- The rev2 proposal page is a wiki copy dated 2026-10-25 (status: review) and is truncated in the wiki; later delivery state is in FW-003.
- [cross-lane: type=read, intent=read ../ai-parrot/sdd/proposals/semantic-layer-rev2.proposal.md §3–§6 on disk; the wiki page is truncated after "What Changes"]
