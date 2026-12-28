---
id: FW-009
query_id: Q009
type: wiki_query
lane: wiki
intent: "Slug visibility / principal resolution / user filter injection in querysource.auth."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-009 — querysource.auth already has the three pieces OData authorization needs: visible-slug listing, single PBAC gate, server-side row filters

## Summary

The query landed on the `querysource/auth` directory page (11 modules). Relevant ones: (1) `slug_visibility.py` (FEAT-148): `resolve_principal(request, session)` classifies the caller as SUPERUSER / PROGRAMS / AUTHZ / NO_PROGRAMS / NONE; `build_program_predicate` turns that into a SQL pre-filter (`lower("program_slug") = ANY($n::text[])` including `default` on the legacy store; on a tenant store deny unless the tenant name is in the caller's programs; NONE/NO_PROGRAMS deny all; SUPERUSER/AUTHZ allow all); `filter_visible` / `can_access` then apply PBAC `slug:describe` with optional `slug:execute` fallback, fail-closed. This is exactly "service document and $metadata list only the caller's slugs". (2) `request_gate.py` (FEAT-160): `enforce_request_pbac(request, resource_type, resource_name, action, ...)` is the handler-independent single-decision gate, 404 on deny, no-op when `app['security']` is absent, fail-closed without a session; `get_request_session` memoizes on `request['user_session']`. (3) `user_filter.py` (FEAT-184): per-definition `user_filter_options` (`rules: [{column, attribute, operator eq|in, required}]`, `program` restriction, `bypass`) compiled by `compile_user_filter` into parser predicates from the caller's identity claims — the server-side "client filter injected, never trust the incoming $filter" of brief §4.4. (4) `principal.py` (FEAT-150): `QSPrincipal(user_id, username, groups, roles, programs, superuser, tenant_id, channel, authz_backend)` for request-less enforcement.

## Citations

- path: `querysource/auth`
  wiki_page_id: `querysource::dir:querysource/auth`
  score: 1
  excerpt: |
    - enforcement.py — Request-optional PBAC evaluation core shared by handlers, describe and QS (FEAT-150).
    - principal.py — Public caller identity for programmatic (request-less) PBAC enforcement (FEAT-150).
    - request_gate.py — Request-scoped PBAC gate usable from any aiohttp view (FEAT-160).
    - slug_visibility.py — Slug visibility for the describe API (FEAT-148).
    - user_filter.py — Per-user automatic filtering rules (``user_filtering`` / ``user_filter_options``).
    - identity_tokens.py — Delegated identity-token resolution for MultiQS sources (FEAT-159).
    - credentials.py — Per-user credential resolver for driver layer.

- path: `querysource/auth/slug_visibility.py`
  lines: 184-210
  symbol: `build_program_predicate`
  wiki_page_id: `querysource::sym:querysource/auth/slug_visibility.py#build_program_predicate`
  excerpt: |
    if principal.kind in (PrincipalKind.NONE, PrincipalKind.NO_PROGRAMS):
        return ProgramPredicate(deny_all=True)
    if principal.kind in (PrincipalKind.SUPERUSER, PrincipalKind.AUTHZ):
        return ProgramPredicate()
    if principal.kind == PrincipalKind.PROGRAMS:
        if store.has_program_slug:
            programs_with_default = sorted(set(principal.programs) | {"default"})
            sql = f'lower("program_slug") = ANY(${param_index}::text[])'
        else:
            deny_all = tenant_lower not in principal.programs

- path: `querysource/auth/slug_visibility.py`
  lines: 100-168
  symbol: `resolve_principal`
  wiki_page_id: `querysource::sym:querysource/auth/slug_visibility.py#resolve_principal`
  excerpt: |
    if session is None:
        if QS_PBAC_ALLOW_SESSIONLESS_AUTHZ:
            authz_backend = request.get(AUTHZ_BACKEND_KEY)
            if authz_backend:
                userinfo = {'username': f'authz:{backend}', 'groups': ['authorized', backend], 'roles': []}
                return Principal(kind=PrincipalKind.AUTHZ, ...)
        return Principal(kind=PrincipalKind.NONE, session=None)

- path: `querysource/auth/slug_visibility.py`
  lines: 259-326
  symbol: `filter_visible`
  wiki_page_id: `querysource::sym:querysource/auth/slug_visibility.py#filter_visible`
  excerpt: |
    Order-preserving subset allowed by primary OR fallback; fail-closed; allow-all when PBAC disabled.

- path: `querysource/auth/slug_visibility.py`
  lines: 329-368
  symbol: `can_access`
  wiki_page_id: `querysource::sym:querysource/auth/slug_visibility.py#can_access`
  excerpt: |
    Non-raising single-slug check; same semantics as filter_visible.

- path: `querysource/auth/slug_visibility.py`
  lines: 385-422
  symbol: `tenant_store`
  wiki_page_id: `querysource::sym:querysource/auth/slug_visibility.py#tenant_store`
  excerpt: |
    DescribeStore for a registered FEAT-147 tenant; None when not available.

- path: `querysource/handlers/describe.py`
  lines: 104-154
  symbol: `QueryDescribe._load_visible`
  wiki_page_id: `querysource::sym:querysource/handlers/describe.py#QueryDescribe._load_visible`
  excerpt: |
    if not await can_access(
        request, principal, slug, "slug:describe", _execute_fallback(),
        detached=not store.has_program_slug,
    ):
        raise web.HTTPNotFound()

- path: `querysource/auth/request_gate.py`
  lines: 65-197
  symbol: `enforce_request_pbac`
  wiki_page_id: `querysource::sym:querysource/auth/request_gate.py#enforce_request_pbac`
  excerpt: |
    """Evaluate a single PBAC decision; raise web.HTTPNotFound on deny.
    Fast-path no-op when PBAC is not active (``app['security']`` absent).
    Fail-closed: if PBAC is enabled but no session can be extracted, the
    request is denied with 404."""

- path: `querysource/auth/user_filter.py`
  lines: 89-102
  symbol: `UserFilterOptions`
  wiki_page_id: `querysource::sym:querysource/auth/user_filter.py#UserFilterOptions`
  excerpt: |
    rules: tuple[UserFilterRule, ...] = ()
    program: ProgramRestriction = ProgramRestriction()
    bypass: tuple[str, ...] = (SUPERUSER_BYPASS,)

- path: `querysource/auth/user_filter.py`
  lines: 243-299
  symbol: `compile_user_filter`
  wiki_page_id: `querysource::sym:querysource/auth/user_filter.py#compile_user_filter`
  excerpt: |
    Compile the definition's rules into parser predicates for one caller.

- path: `querysource/auth/principal.py`
  lines: 21-126
  symbol: `QSPrincipal`
  wiki_page_id: `querysource::sym:querysource/auth/principal.py#QSPrincipal`
  excerpt: |
    """Identity of the user a library caller acts on behalf of.
    Only identity/claims used by PBAC policies. ``tenant_id`` and ``channel``
    are informational (logs); they never select a store and never enter the
    evaluation userinfo."""

## Notes

- The lexical query scored the directory page 1.00 and no symbol directly; the four modules were reached by `page` on the directory and then on each file (depth 2-3).
- Deny semantics differ by layer: PBAC deny = 404 (never 403) on execution and describe; `UserFilterDenied` = generic 403 `access_denied`. OData clients (Power BI) must be shown consistent statuses.
- `user_filter.py` claims resolvable in rules: `user_id, username, groups, roles, programs, superuser, tenant_id`, then raw `userinfo`; an AUTHZ (sessionless backend) principal only exposes `groups`/`roles` (`_AUTHZ_CLAIMS`) and a rule needing another attribute is denied (`authz_principal`). An Entra-token principal therefore must be mapped to a real user identity (with the attributes the rules reference, e.g. a client id) rather than to a bare "authorized" principal.
- Tenant stores use a detached evaluator (cleared decision cache) so decisions never leak across tenants with identically-named slugs.
- [cross-lane: type=read, intent=querysource/auth/enforcement.py — build_eval_context / evaluate signatures to drive PBAC from a QSPrincipal built out of Entra claims]
- [cross-lane: type=grep, intent=where compile_user_filter is invoked (parsers / QS) to confirm filters are applied on every execution path including residual plans]
