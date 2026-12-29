---
id: FW-004
query_id: Q004
type: wiki_related
lane: wiki
intent: "Neighbours of the qsurl handler: capabilities, residual, plan, parser."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-004 — Graph neighbours of handlers/qsurl.py are only its own symbols, its test and its directory

## Summary

`wikitoolkit related` on the qsurl handler file returns 6 `defines` edges (the class and its 5 methods), one inbound `references` edge from `tests/handlers/test_qsurl_service.py`, and the `contains` edge from `querysource/handlers/`. The graph carries no import edges to `querysource/qsurl/translate.py`, `capabilities.py`, `residual.py` or `plan.py`; those modules were reached through `wiki query` instead (see Notes). Test coverage of the precedent lives in tests/handlers/test_qsurl_service.py, tests/qsurl/ (17 entries) and tests/e2e/test_qsurl_dry_run.py.

## Citations

- path: `querysource/handlers/qsurl.py`
  lines: 27-159
  symbol: `QSUrlService.query`
  wiki_page_id: `querysource::sym:querysource/handlers/qsurl.py#QSUrlService.query`
  excerpt: |
    → (defines) QSUrlService.query

- path: `tests/handlers/test_qsurl_service.py`
  wiki_page_id: `querysource::file:tests/handlers/test_qsurl_service.py`
  excerpt: |
    ← (references) tests/handlers/test_qsurl_service.py

- path: `querysource/handlers`
  wiki_page_id: `querysource::dir:querysource/handlers`
  excerpt: |
    ← (contains) querysource/handlers/  — directory overview lists 19 entries

- path: `querysource/qsurl/translate.py`
  wiki_page_id: `querysource::file:querysource/qsurl/translate.py`
  score: 0.04
  excerpt: |
    Split a qsurl IR into pushdown ``conditions`` and an in-memory ``ResidualPlan``.

- path: `tests/e2e/test_qsurl_dry_run.py`
  wiki_page_id: `querysource::file:tests/e2e/test_qsurl_dry_run.py`
  score: 0.46
  excerpt: |
    qsurl end-to-end on the dry-run harness: split -> QS (real dialect parsers, FEAT-152).

- path: `tests/qsurl/test_qs_residual.py`
  wiki_page_id: `querysource::file:tests/qsurl/test_qs_residual.py`
  score: 0.03
  excerpt: |
    QS residual stage: both result paths, cost guard, empty result (spec AC12).

- path: `tests/qsurl/test_parity.py`
  wiki_page_id: `querysource::file:tests/qsurl/test_parity.py`
  score: 0.14
  excerpt: |
    Rust and Lark qsurl back-ends must produce byte-identical IR (spec AC3).

- path: `sdd/tasks/index/qsurl-parser.json`
  wiki_page_id: `querysource::file:sdd/tasks/index/qsurl-parser.json`
  score: 0.72
  excerpt: |
    (task index of FEAT-152 qsurl-parser)

## Notes

- Import relations are not modelled as edges for this file, so "related" under-reports; the real neighbours are named in the file's imports: `..qsurl` (`QSUrlError`, `parse`), `..qsurl.translate.split`, `..queries.qs.QS`, `..tenants.QueryIdentity`, `..outputs.DataOutput`, `..types` (`graph_ouputs`, `mime_supported`).
- [cross-lane: type=glob, intent=list querysource/qsurl/*.py and rust/qsurl/ to enumerate IR/plan/capabilities/residual modules]
