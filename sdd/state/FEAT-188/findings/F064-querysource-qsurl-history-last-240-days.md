---
id: F064
query_id: "Q073"
type: git_log
intent: "qsurl evolution (IR stability)."
executed_at: 2026-12-27T23:35:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FG-003]
---

# F064 — querysource/qsurl/ history, last 240 days

## Summary

12 commits in total (not capped), 2026-09-24 .. 2026-10-08, single author Jesus Lara. The package was created in one burst on 2026-09-24 (FEAT qsurl-parser: core parse API, translate.split, residual evaluator, Lark fallback, GBNF export), had review fixes on 2026-09-25, was remapped onto the shared operator table on 2026-10-07 (FEAT-180 filter-with-partial-matching, TASK-852/853) and received its last change on 2026-10-08 (residual regex on RE2 only). No commits since 2026-10-08 (~80 days). Implication: the IR / translate.split contract is young (3 months) but quiet; it is a reasonable target for an OData $filter/$orderby/$top/$skip compiler, with the caveat that the operator vocabulary was reshaped once already (faf6215c).

## Citations

- path: `querysource/qsurl/`
  symbol: `9cbb4126`
  excerpt: |
    9cbb4126 2026-10-08 Jesus Lara — fix(qsurl): TASK-858 — evaluate residual regex leaves on RE2 only (issue:2241b8e60919)

- path: `querysource/qsurl/`
  symbol: `4a006741`
  excerpt: |
    4a006741 2026-10-07 Jesus Lara — Merge origin/dev into feat-FEAT-180-filter-with-partial-matching

- path: `querysource/qsurl/`
  symbol: `e698954d`
  excerpt: |
    e698954d 2026-10-07 Jesus Lara — style(filter-with-partial-matching): TASK-853 — engine lint autofix

- path: `querysource/qsurl/`
  symbol: `faf6215c`
  excerpt: |
    faf6215c 2026-10-07 Jesus Lara — feat(filter-with-partial-matching): TASK-853 — qsurl pushdown/residual remap onto oper...
    files touched: docs/QSURL.md (32), querysource/providers/bigquery.py (+3), querysource/providers/mysql.py (+3), querysource/providers/sqlserver.py (+3), querysource/qsurl/residual.py (29), querysource/qsurl/translate.py (27), tests/e2e/test_qsurl_dry_run.py, tests/qsurl/test_provider_capabilities.py, tests/qsurl/test_residual.py, tests/qsurl/test_translate.py

- path: `querysource/qsurl/`
  symbol: `d96a7ea2`
  excerpt: |
    d96a7ea2 2026-10-07 Jesus Lara — fix: pandas 3 residuals and green test suite

- path: `querysource/qsurl/`
  symbol: `6d3f11d8`
  excerpt: |
    6d3f11d8 2026-10-07 Jesus Lara — feat(filter-with-partial-matching): TASK-852 — engine-committed coder deliverable

- path: `querysource/qsurl/`
  symbol: `acb6bdf5`
  excerpt: |
    acb6bdf5 2026-09-25 Jesus Lara — fix(qsurl-parser): resolve deferred code-review findings (issue:48c9b3050a0c, issue:22...

- path: `querysource/qsurl/`
  symbol: `57f0a47b`
  excerpt: |
    57f0a47b 2026-09-24 Jesus Lara — feat(qsurl-parser): TASK-768 — GBNF export of the qsurl grammar (to_gbnf)

- path: `querysource/qsurl/`
  symbol: `d9322df6`
  excerpt: |
    d9322df6 2026-09-24 Jesus Lara — feat(qsurl-parser): TASK-766 — Lark fallback parser (grammar.lark + _fallback.py)

- path: `querysource/qsurl/`
  symbol: `210404b3`
  excerpt: |
    210404b3 2026-09-24 Jesus Lara — feat(qsurl-parser): TASK-772 — residual evaluator (eval-free pandas stage)

- path: `querysource/qsurl/`
  symbol: `1c6690a9`
  excerpt: |
    1c6690a9 2026-09-24 Jesus Lara — feat(qsurl-parser): TASK-771 — IR to pushdown conditions + ResidualPlan (translate.split)
    files touched: querysource/qsurl/translate.py (+306, new), tests/qsurl/test_translate.py (+177, new)

- path: `querysource/qsurl/`
  symbol: `0e29361c`
  excerpt: |
    0e29361c 2026-09-24 Jesus Lara — feat(qsurl-parser): TASK-765 — qsurl Python package core (parse API, QSUrlError, capab...

## Notes

faf6215c shows pushdown capabilities are also declared on providers (bigquery/mysql/sqlserver each +3 lines), so capability data is not only in querysource/qsurl/. Test suites to extend: tests/qsurl/, tests/e2e/test_qsurl_dry_run.py.
