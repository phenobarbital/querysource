---
id: F065
query_id: "Q074"
type: git_log
intent: "navigator-auth Azure backend history."
executed_at: 2026-12-27T23:35:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FG-004]
---

# F065 — navigator_auth/backends/azure.py history, last 240 days

## Summary

20 commits (cap reached; visible range 2026-10-23 .. 2026-12-27), author Jesus Lara. Dominant theme: hardening of the interactive Azure login flow — provider token capture/refresh (FEAT-103, TASK-106..109), MSAL refresh off the event loop, silent-token cache fixes, binding OAuth logins and identity links to the originating browser, redaction of token-bearing logs, and (ae7b6f6, 2026-12-16) federated device authorization. The inbound-Bearer validation path is older and falls outside the 20-commit cap: a pickaxe on "verify_external_token" finds 01b4034 (TASK-048, ExternalAuth contract) and 76eafec (TASK-049, audience-bound Azure implementation), both 2026-09-04, and no later commit changing the occurrence count of that string in azure.py, external.py or middlewares/. Implication: AzureAuth.verify_external_token exists since 2026-09-04 and has been stable while the rest of the backend churned; Entra access-token validation for Power BI can build on it, but the surrounding file is a high-churn area.

## Citations

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `a0be4f0`
  excerpt: |
    a0be4f0 2026-12-27 Jesus Lara — fix(login): redirect backends never take a password at /api/v1/login

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `cb9cd82`
  excerpt: |
    cb9cd82 2026-12-27 Jesus Lara — fix: remove debug prints leaking session and user data to stdout

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `1c0516b`
  excerpt: |
    1c0516b 2026-12-24 Jesus Lara — fix(identities): bind every identity link to the browser that started it

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `5ed7c28`
  excerpt: |
    5ed7c28 2026-12-24 Jesus Lara — fix(external): bind every OAuth login to the browser that started it

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `fbab1db`
  excerpt: |
    fbab1db 2026-12-24 Jesus Lara — fix(invalidate-user-sessions): code review fixes

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `ae7b6f6`
  excerpt: |
    ae7b6f6 2026-12-16 Jesus Lara — feat(oauth2-federated-device-authorization): TASK-227 — engine-committed coder deliverable
    files touched: navigator_auth/backends/adfs.py (20), navigator_auth/backends/azure.py (+8), navigator_auth/backends/external.py (+43), navigator_auth/backends/oauth2/backend.py (+52), tests/test_oauth2_upstream_idp.py (+48)

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `6a0fc1e`
  excerpt: |
    6a0fc1e 2026-11-12 Jesus Lara — fix(azure): refresh a .default login grant with the selector alone

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `51c4b37`
  excerpt: |
    51c4b37 2026-11-11 Jesus Lara — identities

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `073c426`
  excerpt: |
    073c426 2026-10-23 Jesus Lara — Merge branch 'dev' of github.com:phenobarbital/navigator-auth into dev

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `48ac4c4`
  excerpt: |
    48ac4c4 2026-10-23 Jesus Lara — Merge branch 'dev' of github.com:phenobarbital/navigator-auth into dev

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `4337c4e`
  excerpt: |
    4337c4e 2026-10-23 Jesus Lara — Merge origin/dev into feat-FEAT-103-external-provider-token-capture

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `027a8ff`
  excerpt: |
    027a8ff 2026-10-23 Jesus Lara — fix(azure): run the login body on a silent-token cache hit

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `e23a48a`
  excerpt: |
    e23a48a 2026-10-23 Jesus Lara — fix(identity): refresh a provider-cached login grant before publishing it

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `fae70b8`
  excerpt: |
    fae70b8 2026-10-23 Jesus Lara — fix(bug-identity): log only MSAL result keys, not token-bearing payload

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `61c42f3`
  excerpt: |
    61c42f3 2026-10-23 Jesus Lara — style: apply black formatting (post sdd-worker)

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `e84f817`
  excerpt: |
    e84f817 2026-10-23 Jesus Lara — feat(bug-identity): TASK-117 — stop reflecting error detail in failed_redirect

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `e46b64b`
  excerpt: |
    e46b64b 2026-10-23 Jesus Lara — fix(external-provider-token-capture): run MSAL refresh off the event loop (review finding)

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `e44c9eb`
  excerpt: |
    e44c9eb 2026-10-23 Jesus Lara — feat(external-provider-token-capture): TASK-109 — split AZURE_FLOW_TTL from max_age

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `d5bbc46`
  excerpt: |
    d5bbc46 2026-10-23 Jesus Lara — feat(external-provider-token-capture): TASK-108 — redact provider tokens in check_crede...

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `0d81a52`
  excerpt: |
    0d81a52 2026-10-23 Jesus Lara — feat(external-provider-token-capture): TASK-106 — get_live_provider_token + refresh_pro...

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `76eafec`
  excerpt: |
    76eafec 2026-09-04 Jesus Lara — feat(external-token-exchange): TASK-049 — Azure verify_external_token (audience-bound) ...
    files touched: navigator_auth/backends/azure.py (153 changed), tests/test_azure_token_verifier.py (+227, new); 2 files, +374/-6

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  symbol: `01b4034`
  excerpt: |
    01b4034 2026-09-04 Jesus Lara — feat(external-token-exchange): TASK-048 — ExternalAuth.verify_external_token contract +...

## Notes

The last two citations (76eafec, 01b4034) come from `git log -S verify_external_token -- navigator_auth/backends/azure.py navigator_auth/backends/external.py navigator_auth/middlewares/` (no --since). Only these two commits change the number of occurrences of that string across the three paths. 76eafec touches only azure.py and its test; the file list of 01b4034 was not retrieved, so whether any middleware strategy calls verify_external_token is NOT established here — to be confirmed by the wiki/codebase lanes.
