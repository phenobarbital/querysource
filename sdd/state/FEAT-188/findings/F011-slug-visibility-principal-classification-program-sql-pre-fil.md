---
id: F011
query_id: "Q038"
type: read
intent: "Slug visibility: which slugs a principal may list (service document filter)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-011]
---

# F011 — slug_visibility: Principal classification + program SQL pre-filter + PBAC filter_visible (bulk) / can_access (single)

## Summary

`querysource/auth/slug_visibility.py` (422 lines) is the reusable visibility layer. `resolve_principal(request, session)` never raises and classifies the caller as `SUPERUSER | PROGRAMS | AUTHZ | NO_PROGRAMS | NONE` from the navigator-auth session userinfo (`superuser`, `programs`, `groups`); a sessionless request is `AUTHZ` only when `QS_PBAC_ALLOW_SESSIONLESS_AUTHZ` and the authz backend marked the request. `build_program_predicate` yields deny-all for NONE/NO_PROGRAMS, allow-all for SUPERUSER/AUTHZ, and `lower("program_slug") = ANY($n::text[])` (caller programs + `default`) for PROGRAMS; in a tenant store it denies unless the tenant is among the caller's programs. `filter_visible` then bulk-evaluates PBAC with `evaluator.filter_resources(ResourceType.SLUG, names, action)` with an optional fallback action, fail-closed, allow-all when PBAC is disabled.

## Citations

- path: `querysource/auth/slug_visibility.py`
  lines: 26-33
  symbol: `PrincipalKind`
  excerpt: |
    class PrincipalKind(str, Enum):
        """Caller classification (spec §2 principal table)."""
    
        SUPERUSER = "superuser"
        PROGRAMS = "programs"
        AUTHZ = "authz"
        NO_PROGRAMS = "no_programs"
        NONE = "none"

- path: `querysource/auth/slug_visibility.py`
  lines: 36-44
  symbol: `Principal`
  excerpt: |
    @dataclass(frozen=True)
    class Principal:
        """Resolved caller identity for describe checks."""
    
        kind: PrincipalKind
        userinfo: dict = field(default_factory=dict)
        groups: tuple[str, ...] = ()
        programs: tuple[str, ...] = ()
        session: Any = None

- path: `querysource/auth/slug_visibility.py`
  lines: 47-55
  symbol: `DescribeStore`
  excerpt: |
    @dataclass(frozen=True)
    class DescribeStore:
        """Definitions table addressed by the describe API (NOT FEAT-147's QueryStore)."""
    
        schema: str
        table: str
        has_program_slug: bool = True
        tenant: str | None = None
        loader: Callable[[Any, str], Awaitable[Any]] | None = None

- path: `querysource/auth/slug_visibility.py`
  lines: 100-168
  symbol: `resolve_principal`
  excerpt: |
        # Check for superuser
        if userinfo.get('superuser') is True:
            groups = tuple(str(g).lower() for g in userinfo.get('groups', []))
            programs = normalize_programs(userinfo.get('programs'))
            return Principal(
                kind=PrincipalKind.SUPERUSER,
                userinfo=userinfo,
                groups=groups,
                programs=programs,
                session=session
    # (excerpt = lines 137-146)

- path: `querysource/auth/slug_visibility.py`
  lines: 103-125
  symbol: `resolve_principal (sessionless AUTHZ)`
  excerpt: |
                authz_backend = request.get(AUTHZ_BACKEND_KEY)
                if authz_backend:
                    backend = str(authz_backend)
                    userinfo = {
                        'username': f'authz:{backend}',
                        'groups': ['authorized', backend],
                        'roles': [],
                    }
                    groups = tuple(str(g).lower() for g in userinfo.get('groups', []))
                    return Principal(
    # (excerpt = lines 110-119)

- path: `querysource/auth/slug_visibility.py`
  lines: 184-210
  symbol: `build_program_predicate`
  excerpt: |
        if principal.kind == PrincipalKind.PROGRAMS:
            if store.has_program_slug:
                # Include 'default' in the programs list
                programs_with_default = sorted(set(principal.programs) | {"default"})
                sql = f'lower("program_slug") = ANY(${param_index}::text[])'
                return ProgramPredicate(sql=sql, args=(programs_with_default,))
            else:
                # Tenant mode: deny if tenant not in programs
                tenant_lower = (store.tenant or "").lower()
                deny_all = tenant_lower not in principal.programs
    # (excerpt = lines 197-206)

- path: `querysource/auth/slug_visibility.py`
  lines: 259-326
  symbol: `filter_visible`
  excerpt: |
            ctx = _eval_context(request, principal)
            
            # Primary action check
            primary_result = evaluator.filter_resources(
                ctx=ctx,
                resource_type=ResourceType.SLUG,
                resource_names=slugs_list,
                action=primary_action,
                env=Environment(),
            )
    # (excerpt = lines 288-297)

- path: `querysource/auth/slug_visibility.py`
  lines: 269-277
  symbol: `filter_visible (PBAC off / no evaluator)`
  excerpt: |
        pbac_enabled, evaluator = _evaluator_state(request, detached=detached)
        
        # PBAC disabled - allow all
        if not pbac_enabled:
            return list(slugs)
        
        # PBAC enabled but no evaluator - deny all
        if evaluator is None:
            return []

- path: `querysource/auth/slug_visibility.py`
  lines: 371-382
  symbol: `describe_grants`
  excerpt: |
    async def describe_grants(
        request: web.Request, principal: Principal, slug: str, *, detached: bool = False,
    ) -> DescribeGrants:
        """raw = slug:describe_raw (no fallback, raw_query:execute never implies it); admin = is_admin.
    
        Args:
            detached: Pass True for tenant-store callers — see :func:`_evaluator_state`.
        """
        return DescribeGrants(
            raw=await can_access(request, principal, slug, "slug:describe_raw", detached=detached),
    # ... (excerpt = lines 371-380)

## Notes

- This is exactly the "credential resolves to a client; service document lists only its slugs" mechanism of brief 4.4 — but keyed on `programs` + PBAC policies, not on a "client" entity. The principal model has no `client_id`/`tid` field: mapping an Entra `tid` or an API key to a client must land in `userinfo.programs` / `groups` (navigator-auth side) to be honoured here.
- Functions not read in detail (outline only): `normalize_programs` L67-97, `legacy_store` L176-181, `is_admin` L213-225, `can_access` L329-368, `tenant_store` L385-422.
- Note there are TWO principal types: this `Principal` (describe/visibility) and `QSPrincipal` in `querysource/auth/principal.py` (library callers, FC-010).
