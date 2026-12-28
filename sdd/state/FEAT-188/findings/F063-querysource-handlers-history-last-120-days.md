---
id: F063
query_id: "Q072"
type: git_log
intent: "Recent handler changes (service/qsurl/describe)."
executed_at: 2026-12-27T23:35:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FG-002]
---

# F063 — querysource/handlers/ history, last 120 days

## Summary

20 commits (cap reached; visible range 2026-09-30 .. 2026-12-27), authors Jesus Lara / Jesus / Juan2coder. Dominant theme: PBAC gates being added to every handler family (QueryManager slug:view, slug move, driver:query on the direct driver route, MultiQS hooks) plus query-run logging (FEAT-186 log-queries-run, TASK-969) and bound parameters in VariablesService SQL (TASK-967). No commit in the window mentions qsurl handler changes in its subject, i.e. querysource/handlers/qsurl.py looks stable in the last ~3 months. Implication: a new /odata handler must follow the now-established pattern (resolve caller identity, PBAC gate, 403 on denial, query log entry) — 4537e623 and 62850062 are the two reference commits for how handlers/service.py does it.

## Citations

- path: `querysource/handlers/`
  symbol: `62850062`
  excerpt: |
    62850062 2026-12-27 Jesus Lara — feat(auth): scope navigator-auth 1.0 API keys to stored queries and audit HTTP usage
    files touched: querysource/handlers/service.py (19), querysource/handlers/tenant.py (+35), querysource/handlers/multi.py (-3) among 47 files

- path: `querysource/handlers/`
  symbol: `53c9f13f`
  excerpt: |
    53c9f13f 2026-12-24 Jesus Lara — Merge origin/dev into feat-FEAT-186-log-queries-run

- path: `querysource/handlers/`
  symbol: `4435b787`
  excerpt: |
    4435b787 2026-12-24 Jesus Lara — feat(fix-permissions-datasource): TASK-967 — bind parameters in VariablesService SQL

- path: `querysource/handlers/`
  symbol: `fcd01030`
  excerpt: |
    fcd01030 2026-12-24 Jesus Lara — style(fix-permissions-datasource): TASK-965 — engine lint autofix

- path: `querysource/handlers/`
  symbol: `ac392200`
  excerpt: |
    ac392200 2026-12-24 Jesus Lara — feat(fix-permissions-datasource): TASK-965 — engine-committed coder deliverable

- path: `querysource/handlers/`
  symbol: `a06393c9`
  excerpt: |
    a06393c9 2026-12-24 Jesus Lara — feat(log-queries-run): TASK-969 — engine-committed coder deliverable

- path: `querysource/handlers/`
  symbol: `4537e623`
  excerpt: |
    4537e623 2026-12-03 Jesus Lara — fix(pbac-based-per-user-filter): resolve caller identity without the PBAC gate and ans...
    files touched: querysource/handlers/multi.py (+10), querysource/handlers/service.py (+31), querysource/queries/multi/__init__.py, querysource/queries/obj.py, querysource/queries/qs.py (+14), tests/live/test_live_user_filtering.py (+296), tests/test_qs_user_filtering.py (+23)

- path: `querysource/handlers/`
  symbol: `c24da489`
  excerpt: |
    c24da489 2026-10-29 Juan2coder — fix(querysource-management-pbac): FEAT-182 review — PEP 8 blank lines; review report

- path: `querysource/handlers/`
  symbol: `2452fbc0`
  excerpt: |
    2452fbc0 2026-10-29 Juan2coder — feat(querysource-management-pbac): TASK-946 — QS_DESCRIBE_EXECUTE_FALLBACK flag

- path: `querysource/handlers/`
  symbol: `9335b717`
  excerpt: |
    9335b717 2026-10-29 Juan2coder — feat(querysource-management-pbac): TASK-945 — driver:query on direct driver route, raw...

- path: `querysource/handlers/`
  symbol: `d077fada`
  excerpt: |
    d077fada 2026-10-29 Juan2coder — feat(querysource-management-pbac): TASK-944 — PBAC gate for slug move and query-store ...

- path: `querysource/handlers/`
  symbol: `18cd37be`
  excerpt: |
    18cd37be 2026-10-29 Juan2coder — feat(querysource-management-pbac): TASK-943 — QueryManager PBAC gate (slug:view / slug...

- path: `querysource/handlers/`
  symbol: `6e99c6e1`
  excerpt: |
    6e99c6e1 2026-10-20 Jesus — fix(FEAT-176): restore the v1 wire envelope and add the move's missing guards

- path: `querysource/handlers/`
  symbol: `67139d76`
  excerpt: |
    67139d76 2026-10-20 Juan2coder — feat(FEAT-176): has_program_slug store model, legacy contract repair, simple query move

- path: `querysource/handlers/`
  symbol: `87f6f34b`
  excerpt: |
    87f6f34b 2026-10-15 Jesus — fix(semantic-layer): resolve all FEAT-175 review findings

- path: `querysource/handlers/`
  symbol: `2f193dd1`
  excerpt: |
    2f193dd1 2026-10-15 Jesus — feat(semantic-layer): TASK-906 — engine-committed coder deliverable

- path: `querysource/handlers/`
  symbol: `bea47a7c`
  excerpt: |
    bea47a7c 2026-10-08 Jesus Lara — docs(handlers): guardrail on AbstractHandler.Error(detail=...) public message

- path: `querysource/handlers/`
  symbol: `04a25194`
  excerpt: |
    04a25194 2026-09-30 Juan2coder — Merge remote-tracking branch 'origin/feat-FEAT-160-multi-scheduler-admin-gate' into fe...

- path: `querysource/handlers/`
  symbol: `1f039805`
  excerpt: |
    1f039805 2026-09-30 Juan2coder — feat(multi-source-hooks): TASK-825 — MultiQS hook wiring, PBAC gate, validation

- path: `querysource/handlers/`
  symbol: `f3b37ed5`
  excerpt: |
    f3b37ed5 2026-09-30 Juan2coder — Merge remote-tracking branch 'origin/dev' into feat-FEAT-160-multi-scheduler-admin-gate

## Notes

2452fbc0 introduces a QS_DESCRIBE_EXECUTE_FALLBACK flag (relevant to per-slug metadata / $metadata generation). bea47a7c documents a guardrail on AbstractHandler.Error(detail=...) public messages — relevant to OData error payloads.
