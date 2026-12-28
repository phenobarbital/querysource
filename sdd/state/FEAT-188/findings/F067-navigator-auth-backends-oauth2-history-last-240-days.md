---
id: F067
query_id: "Q076"
type: git_log
intent: "navigator-auth OAuth2 AS history."
executed_at: 2026-12-27T23:35:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FG-006]
---

# F067 — navigator_auth/backends/oauth2/ history, last 240 days

## Summary

20 commits (cap reached) all dated 2026-12-26 .. 2026-12-27, authors Jesus Lara / phenobarbital (merges) — the 20-commit cap covers only two days, so this is the most actively changing area of navigator-auth. Themes: FEAT-142 oauth2-outbound-identity (TASK-391/392, merged via PR #721; 548f4fa adds +138 to backend.py with tests/test_oauth2_resource_introspection.py), FEAT-136 oauth2-clients-table, FEAT-135 basicauth-hardcut-get-encrypted-credentials (PR #702), login brute-force / device-cookie challenge, grant-record and JTI/replay integrity fixes, and CodeQL alert fixes. Implication: the OAuth2 authorization server is functional but in heavy flux (multiple features merged in the last 48h before this research); using it as the "gateway" token issuer for non-Entra Power BI customers is plausible, but the proposal should pin a navigator-auth version and treat its API as moving. The "basicauth-hardcut" feature name signals Basic-auth semantics were just tightened, relevant to any Power BI Basic(API key) option.

## Citations

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `b778500`
  excerpt: |
    b778500 2026-12-27 Jesus Lara — fix(security): resolve GitHub CodeQL code-scanning alerts

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `e237664`
  excerpt: |
    e237664 2026-12-27 phenobarbital — Merge pull request #721 from phenobarbital/feat-FEAT-142-oauth2-outbound-identity

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `289b2dc`
  excerpt: |
    289b2dc 2026-12-27 Jesus Lara — fix(login-bruteforce-device-cookie-challenge): count login attempts in flight and keep ...

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `cc49e2e`
  excerpt: |
    cc49e2e 2026-12-27 Jesus Lara — fix(oauth2-outbound-identity): resolve the FEAT-142 ledger findings

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `48f6bcb`
  excerpt: |
    48f6bcb 2026-12-27 Jesus Lara — fix(login-bruteforce-device-cookie-challenge): TASK-366 review fixes

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `db1b62f`
  excerpt: |
    db1b62f 2026-12-27 Jesus Lara — style(login-bruteforce-device-cookie-challenge): TASK-368 — engine lint autofix

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `a140728`
  excerpt: |
    a140728 2026-12-27 Jesus Lara — feat(login-bruteforce-device-cookie-challenge): TASK-368 — engine-committed coder deliv...

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `548f4fa`
  excerpt: |
    548f4fa 2026-12-27 Jesus Lara — feat(oauth2-outbound-identity): TASK-392 — engine-committed coder deliverable
    files touched: navigator_auth/backends/oauth2/backend.py (+138/-3), tests/test_oauth2_resource_introspection.py (+417, new)

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `7f48dda`
  excerpt: |
    7f48dda 2026-12-27 Jesus Lara — style(oauth2-outbound-identity): TASK-391 — engine lint autofix

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `0d1bb57`
  excerpt: |
    0d1bb57 2026-12-27 Jesus Lara — feat(oauth2-outbound-identity): TASK-391 — engine-committed coder deliverable

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `e025a51`
  excerpt: |
    e025a51 2026-12-26 phenobarbital — Merge branch 'dev' into feat-FEAT-136-oauth2-clients-table

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `8e18e9d`
  excerpt: |
    8e18e9d 2026-12-26 phenobarbital — Merge pull request #702 from phenobarbital/feat-FEAT-135-basicauth-hardcut-get-encry...

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `6879af4`
  excerpt: |
    6879af4 2026-12-26 Jesus Lara — style: add missing blank line in oauth2 pkce module

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `12cc29c`
  excerpt: |
    12cc29c 2026-12-26 Jesus Lara — fix(oauth2): validate all indexed JTIs and make descendant tracking idempotent

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `cede772`
  excerpt: |
    cede772 2026-12-26 Jesus Lara — style: apply diff-scoped SDD lint

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `a283eac`
  excerpt: |
    a283eac 2026-12-26 Jesus Lara — fix(oauth2): reject incomplete grant records, failed writes and damaged issuance indexes

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `3609d45`
  excerpt: |
    3609d45 2026-12-26 Jesus Lara — fix(oauth2-clients-table): resolve deferred review findings

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `df4be54`
  excerpt: |
    df4be54 2026-12-26 Jesus Lara — fix(oauth2): enforce first-party management and bind replay to the refresh store (FEAT-...

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `0d68d24`
  excerpt: |
    0d68d24 2026-12-26 Jesus Lara — style: apply diff-scoped SDD lint

- path: `../navigator-auth/navigator_auth/backends/oauth2/`
  symbol: `e5aa239`
  excerpt: |
    e5aa239 2026-12-26 Jesus Lara — fix(basicauth-hardcut-get-encrypted-credentials): resolve deferred review findings

## Notes

Earlier related commit outside this path filter's window listing: ae7b6f6 (2026-12-16, oauth2-federated-device-authorization TASK-227) touches navigator_auth/backends/oauth2/backend.py (+52) and navigator_auth/backends/external.py (+43) — see FG-004. History older than 2026-12-26 for this path was not retrieved (cap of 20).
