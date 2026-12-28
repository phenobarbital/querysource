---
id: F028
query_id: "Q042"
type: read
intent: "PBAC enforcement glue."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-028]
---

# F028 — auth/enforcement.py: shared PBAC core — resolve_evaluator, build_eval_context, evaluate, and the request-less enforce_principal

## Summary

`querysource/auth/enforcement.py` (211 lines) is the core used by both the HTTP gate and library callers. `resolve_evaluator(request, detached=)` returns `(pbac_enabled, evaluator)` from `request.app["security"]` / `["policy_evaluator"]` (or the process PBAC runtime when `request is None`); `detached=True` gives a shallow copy with an empty decision cache. `build_eval_context(userinfo=, user=, session=, request=)` builds navigator-auth's `EvalContext` (with a request, or `EvalContext.from_userinfo` without one). `evaluate(evaluator, ctx, resource_type, resource_name, action)` (L122-148) returns an `AccessDecision(allowed, pbac_enabled, matched_policy, reason)`, deny on any exception. `enforce_principal(principal: QSPrincipal, resource_type, resource_name, action, tenant=)` is the request-less gate that raises `QueryAccessDenied`.

## Citations

- path: `querysource/auth/enforcement.py`
  lines: 39-45
  symbol: `AccessDecision`
  excerpt: |
    class AccessDecision:
        """Outcome of one evaluation. pbac_enabled=False means 'no PBAC configured' (allowed=True)."""
    
        allowed: bool
        pbac_enabled: bool
        matched_policy: str | None = None
        reason: str | None = None

- path: `querysource/auth/enforcement.py`
  lines: 70-100
  symbol: `resolve_evaluator`
  excerpt: |
        if request is not None:
            guardian = request.app.get("security")
            if guardian is None:
                return (False, None)
            evaluator = request.app.get("policy_evaluator")
        else:
            runtime = get_pbac_runtime()
            if runtime is None or runtime.guardian is None:
                return (False, None)
            evaluator = runtime.evaluator
    # (excerpt = lines 77-86)

- path: `querysource/auth/enforcement.py`
  lines: 94-98
  symbol: `resolve_evaluator (detached copy)`
  excerpt: |
        if detached:
            detached_evaluator = copy.copy(evaluator)
            detached_evaluator._cache = {}
            detached_evaluator._stats = dict(getattr(evaluator, "_stats", {}))
            return (True, detached_evaluator)

- path: `querysource/auth/enforcement.py`
  lines: 103-119
  symbol: `build_eval_context`
  excerpt: |
        from navigator_auth.abac.context import EvalContext
    
        if request is not None:
            return EvalContext(request=request, user=user, userinfo=userinfo, session=session)
    
        if hasattr(EvalContext, "from_userinfo"):
            return EvalContext.from_userinfo(userinfo, user=user, session=session)
    
        return EvalContext(request=_ServiceRequest(), user=user, userinfo=userinfo, session=session)
    # (excerpt = lines 111-119)

- path: `querysource/auth/enforcement.py`
  lines: 151-211
  symbol: `enforce_principal`
  excerpt: |
        userinfo = principal.to_userinfo()
        user = None if principal.is_authz else userinfo
    
        ctx = build_eval_context(userinfo=userinfo, user=user, session=None, request=None)
        decision = await evaluate(evaluator, ctx, resource_type, resource_name, action)
    # (excerpt = lines 191-195)

## Notes

- `enforce_principal` + `QSPrincipal` is the ready-made path for an OData handler that validates an Entra JWT itself (no navigator session): build a `QSPrincipal` from the token claims and evaluate `slug:execute` without a cookie session.
- `evaluate` body (L122-148) and `_ServiceRequest` (L48-67) known from the wiki outline only.
- Test to mirror: `tests/auth/test_enforcement.py`, `tests/test_request_gate.py`.
