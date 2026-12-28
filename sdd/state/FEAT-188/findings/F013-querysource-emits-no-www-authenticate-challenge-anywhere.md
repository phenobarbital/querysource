---
id: F013
query_id: "Q060"
type: grep
intent: "Any existing WWW-Authenticate challenge emission (needed for Power BI AAD discovery)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-013]
---

# F013 — QuerySource emits no WWW-Authenticate challenge anywhere

## Summary

Case-insensitive search for `WWW-Authenticate|authorization_uri|resource_metadata` over `querysource/**/*.py` returns zero matches. QuerySource never builds a 401 challenge: handlers answer deny / no-session with `web.HTTPNotFound` (404) from the PBAC helpers, and `TenantQueryHandler.service_query` raises a bare `web.HTTPUnauthorized()` without headers. The Power BI "Organizational account" discovery (401 + `WWW-Authenticate: Bearer authorization_uri=...`) is entirely new behaviour.

## Citations

- path: `(grep) querysource/**/*.py`
  lines: n/a
  symbol: `WWW-Authenticate|authorization_uri|resource_metadata`
  excerpt: |
    (no matches)

- path: `querysource/handlers/tenant.py`
  lines: 283-292
  symbol: `TenantQueryHandler.service_query (bare 401/403)`
  excerpt: |
                if (
                    not keyed
                    or request.get("authenticated") is not True
                    or not request.headers.get("X-API-KEY")
                    or not isinstance(claims, dict)
                    or not claims.get("user_id")
                ):
                    raise web.HTTPUnauthorized()
                if request.app.get("security") is None or request.app.get("policy_evaluator") is None:
                    raise web.HTTPForbidden()

- path: `querysource/handlers/abstract.py`
  lines: 420-426
  symbol: `AbstractHandler._enforce_owned_slug (no session -> 404)`
  excerpt: |
                if authz_userinfo is None:
                    self.logger.info(
                        "PBAC denied (no session): slug=%s action=%s",
                        identity.slug,
                        action,
                    )
                    raise web.HTTPNotFound()

## Notes

- The navigator-auth half of this query (does its middleware emit a challenge?) belongs to the other agent [cross-lane: type=codebase-navauth, intent=WWW-Authenticate emission in navigator_auth middlewares/backends and whether an unauthenticated request to a non-excluded route gets 401 or 403].
- Design implication: the OData routes need their own unauthenticated-response path (401 + challenge) that must run BEFORE the PBAC 404 convention, and probably must be excluded from / special-cased in the navigator-auth middleware.
