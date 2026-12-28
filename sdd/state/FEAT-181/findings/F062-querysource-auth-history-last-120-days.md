---
id: F062
query_id: "Q071"
type: git_log
intent: "Recent auth work in QuerySource (API-key scoping, commit 62850062)."
executed_at: 2026-12-27T23:35:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FG-001]
---

# F062 — querysource/auth/ history, last 120 days

## Summary

20 commits (cap reached; window 120 days, visible range 2026-09-24 .. 2026-12-27), authors Jesus Lara / Jesus / Juan2coder. Dominant theme: PBAC hardening in successive SDD features — QSPrincipal + request-optional PBAC core (FEAT pbac-request-credentials, TASK-748..752), request-scoped PBAC helper (TASK-827), PBAC-based per-user filter (TASK-950..960), datasource permission fixes (TASK-961), and finally 62850062 (2026-12-27) scoping navigator-auth 1.0 API keys to stored queries plus HTTP usage audit. Implication: the authorization layer (principal -> slug visibility -> user filter) is recent, actively changing and already credential-agnostic; an OData front-end should reuse it rather than add its own gate, and should expect churn. In 62850062 the only file under querysource/auth/ is pbac.py (+5 lines): API-key scoping landed mostly in services.py, handlers/tenant.py, queries/query_log.py and tests/auth/test_service_apikey.py.

## Citations

- path: `querysource/auth/`
  symbol: `62850062`
  excerpt: |
    62850062 2026-12-27 Jesus Lara — feat(auth): scope navigator-auth 1.0 API keys to stored queries and audit HTTP usage
    files touched: 47 files, +768/-360: app.py, pyproject.toml, uv.lock, querysource/auth/pbac.py (+5), querysource/conf.py, querysource/services.py (25), querysource/handlers/service.py (19), querysource/handlers/tenant.py (+35), querysource/handlers/multi.py, querysource/queries/qs.py (60), querysource/queries/query_log.py (150), querysource/queries/executor.py, querysource/outputs/output.py, parsers/*.pyx, providers/*, policies/HARDENING.md (+52), docs/PBAC_PROGRAMMATIC.md, docs/env.example (+15), tests/auth/test_service_apikey.py (+166, new), tests/test_query_log.py (+170)

- path: `querysource/auth/`
  symbol: `653946da`
  excerpt: |
    653946da 2026-12-24 Jesus Lara — fix(fix-permissions-datasource): TASK-961 review fixes — read userinfo from non-dict S...

- path: `querysource/auth/`
  symbol: `4a1b09f9`
  excerpt: |
    4a1b09f9 2026-12-24 Jesus Lara — feat(fix-permissions-datasource): TASK-961 — engine-committed coder deliverable

- path: `querysource/auth/`
  symbol: `eb1c36de`
  excerpt: |
    eb1c36de 2026-11-03 Jesus — feat(pbac-based-per-user-filter): TASK-960 — redact user_filter_options validation detail

- path: `querysource/auth/`
  symbol: `f1f25e92`
  excerpt: |
    f1f25e92 2026-11-03 Jesus — feat(pbac-based-per-user-filter): TASK-959 — type-restrict identity values before filter_co...

- path: `querysource/auth/`
  symbol: `27837910`
  excerpt: |
    27837910 2026-11-03 Jesus — feat(pbac-based-per-user-filter): TASK-951 — engine-committed coder deliverable

- path: `querysource/auth/`
  symbol: `e2e3fcb9`
  excerpt: |
    e2e3fcb9 2026-11-03 Jesus — style(pbac-based-per-user-filter): TASK-950 — engine lint autofix

- path: `querysource/auth/`
  symbol: `da4fafbd`
  excerpt: |
    da4fafbd 2026-11-03 Jesus — feat(pbac-based-per-user-filter): TASK-950 — engine-committed coder deliverable

- path: `querysource/auth/`
  symbol: `3821e45f`
  excerpt: |
    3821e45f 2026-10-15 Jesus — style(semantic-layer): TASK-899 — engine lint autofix

- path: `querysource/auth/`
  symbol: `f2cedd94`
  excerpt: |
    f2cedd94 2026-10-15 Jesus — feat(semantic-layer): TASK-899 — engine-committed coder deliverable

- path: `querysource/auth/`
  symbol: `938649fb`
  excerpt: |
    938649fb 2026-10-13 Jesus Lara — fix(auth): make PBAC absent-runtime warn-once flag an atomic test-and-set

- path: `querysource/auth/`
  symbol: `f3b37ed5`
  excerpt: |
    f3b37ed5 2026-09-30 Juan2coder — Merge remote-tracking branch 'origin/dev' into feat-FEAT-160-multi-scheduler-admin-gate

- path: `querysource/auth/`
  symbol: `40411d63`
  excerpt: |
    40411d63 2026-09-30 Juan2coder — feat(multi-scheduler-admin-gate): TASK-827 — request-scoped PBAC helper

- path: `querysource/auth/`
  symbol: `7346936a`
  excerpt: |
    7346936a 2026-09-30 Jesus — fix(onedrive-multiqs-source): review fixes — fake repos accept run-as kwargs, kiota patch c...

- path: `querysource/auth/`
  symbol: `57707453`
  excerpt: |
    57707453 2026-09-30 Jesus — style(onedrive-multiqs-source): TASK-805 — engine lint autofix

- path: `querysource/auth/`
  symbol: `4090493a`
  excerpt: |
    4090493a 2026-09-30 Jesus — feat(onedrive-multiqs-source): TASK-805 — engine-committed coder deliverable

- path: `querysource/auth/`
  symbol: `56db7d3c`
  excerpt: |
    56db7d3c 2026-09-24 Jesus Lara — feat(pbac-request-credentials): TASK-752 — slug_visibility delegates evaluation to the...

- path: `querysource/auth/`
  symbol: `9af13771`
  excerpt: |
    9af13771 2026-09-24 Jesus Lara — feat(pbac-request-credentials): TASK-750 — request-optional PBAC evaluation core

- path: `querysource/auth/`
  symbol: `f6e781a6`
  excerpt: |
    f6e781a6 2026-09-24 Jesus Lara — feat(pbac-request-credentials): TASK-749 — process-wide PBAC runtime handle recorded b...

- path: `querysource/auth/`
  symbol: `22a26554`
  excerpt: |
    22a26554 2026-09-24 Jesus Lara — feat(pbac-request-credentials): TASK-748 — QSPrincipal identity type and QueryAccessDe...

## Notes

62850062 also bumps pyproject.toml/uv.lock (navigator-auth 1.0 dependency, per the commit subject) and is the commit immediately before the 5.4.0 release bump (e87d196a). Its commit body is empty; the stat was obtained with `git show --stat 62850062`. Commit messages are truncated where the log output was truncated (trailing "...").
