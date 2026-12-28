---
id: F066
query_id: "Q075"
type: git_log
intent: "navigator-auth middleware history (unified/strategies/apikey)."
executed_at: 2026-12-27T23:35:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FG-005]
---

# F066 — navigator_auth/middlewares/ history, last 240 days

## Summary

20 commits (cap reached; visible range 2026-06-19 .. 2026-12-26), authors Jesus Lara / Jesus. Two phases: (1) 2026-06-19..06-30, the unified middleware refactor — 6054fc5 adds navigator_auth/middlewares/strategies.py (+280) with concrete token strategies for all auth types, dc099d8 aliases the old middleware classes to UnifiedAuthMiddleware, 9c91e02 preserves the token_middleware 3-arg callback, 470ccaf adds SOC2 enforcement / allowed_ips / request sanitization; (2) 2026-09-25..12-26, security hardening — CSRF scoped by authentication mechanism (416a5f8, b0cbabc), system-path hard-deny and probe handling, TrocToken expiry and troctoken-v2 (eced166 rewrites part of strategies.py, -105 lines). No commit subject in the window names API keys. Implication: a new credential type (Entra Bearer, or Basic carrying an API key for Power BI) should be added as a strategy in strategies.py under UnifiedAuthMiddleware; that file was rewritten as recently as 2026-12-26, and CSRF behaviour depends on which mechanism authenticated the request (416a5f8), which matters for non-browser OData clients.

## Citations

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `facddb1`
  excerpt: |
    facddb1 2026-12-26 Jesus Lara — fix(troctoken): keep the ?auth= query transport and redirect_uri

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `469c38e`
  excerpt: |
    469c38e 2026-12-26 Jesus Lara — fix(troctoken-v2): TASK-314 review fixes — resolver denial is 401, not 503

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `708a14f`
  excerpt: |
    708a14f 2026-12-26 Jesus Lara — style(troctoken-v2): TASK-314 — engine lint autofix

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `eced166`
  excerpt: |
    eced166 2026-12-26 Jesus Lara — feat(troctoken-v2): TASK-314 — engine-committed coder deliverable
    files touched: navigator_auth/middlewares/strategies.py (105 changed), navigator_auth/middlewares/troc.py (70), tests/unit/middlewares/test_backward_compat.py (196), tests/unit/middlewares/test_strategies.py (171)

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `514644e`
  excerpt: |
    514644e 2026-12-24 Jesus Lara — fix(oauth2-backend-fixes): code review fixes

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `88e07d0`
  excerpt: |
    88e07d0 2026-12-24 Jesus Lara — style(oauth2-backend-fixes): TASK-289 — engine lint autofix

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `b0cbabc`
  excerpt: |
    b0cbabc 2026-12-24 Jesus Lara — feat(oauth2-backend-fixes): TASK-289 — engine-committed coder deliverable
    files touched: navigator_auth/backends/oauth2/backend.py (9), navigator_auth/middlewares/csrf.py (61), templates/oauth/consent.html, tests/test_csrf_middleware.py (+124), tests/test_oauth2_3lo_example.py (22)

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `a912529`
  excerpt: |
    a912529 2026-12-24 Jesus Lara — fix: expire TrocToken by iat claim with configurable max age

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `55baa6d`
  excerpt: |
    55baa6d 2026-12-24 Jesus Lara — install sdd flow

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `562b08e`
  excerpt: |
    562b08e 2026-11-11 Jesus Lara — feat(probes): add AUTH_PROBE_IGNORE_IPS to skip load balancer health checks

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `b2fb97c`
  excerpt: |
    b2fb97c 2026-11-11 Jesus Lara — feat(security): hard-deny system paths and warn on repeated probes

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `416a5f8`
  excerpt: |
    416a5f8 2026-10-08 Jesus Lara — fix(csrf): scope the check by authentication mechanism, not by Authorization header

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `5df3e94`
  excerpt: |
    5df3e94 2026-09-25 Jesus Lara — fix: propagate secure_cookies to session Secure flag; add CSRF protection

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `f98f5ca`
  excerpt: |
    f98f5ca 2026-06-30 Jesus Lara — added new debug headers

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `1e3ebbc`
  excerpt: |
    1e3ebbc 2026-06-30 Jesus Lara — PDP policy and config auth

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `411916c`
  excerpt: |
    411916c 2026-06-26 Jesus Lara — fix on unified auth middleware

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `470ccaf`
  excerpt: |
    470ccaf 2026-06-19 Jesus — feat(auth): enforce SOC2 auth, add allowed_ips backend and request sanitization

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `9c91e02`
  excerpt: |
    9c91e02 2026-06-19 Jesus — fix(middlewares): preserve token_middleware 3-arg callback signature

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `dc099d8`
  excerpt: |
    dc099d8 2026-06-19 Jesus — refactor(middlewares): alias old middleware classes to UnifiedAuthMiddleware

- path: `../navigator-auth/navigator_auth/middlewares/`
  symbol: `6054fc5`
  excerpt: |
    6054fc5 2026-06-19 Jesus — feat(middlewares): add concrete token strategies for all auth types
    files touched: navigator_auth/middlewares/strategies.py (+280, new), tests/unit/middlewares/test_strategies.py (+231, new)

## Notes

Tests to mirror for a new strategy: tests/unit/middlewares/test_strategies.py and tests/unit/middlewares/test_backward_compat.py (navigator-auth repo).
