---
id: F009
query_id: Q009
type: read
intent: "Can QSPrincipal alone carry a keyed request?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F009 — principal evaluation loses the key evidence

## Summary

No. enforce_principal evaluates with request=None, and credential evidence is read only from the request. Policies using auth_methods or api_keys do not match on that path: a key-specific allow is ignored and, worse, a key-specific deny is lifted. MultiQS also refuses request= together with principal=.

## Citations

- path: `querysource/auth/enforcement.py`
  lines: 194
  symbol: `enforce_principal`
  excerpt: |
        ctx = build_eval_context(userinfo=userinfo, user=user, session=None, request=None)

- path: `querysource/auth/enforcement.py`
  lines: 48-67
  symbol: `_ServiceRequest`
  excerpt: |
    class _ServiceRequest:
        """Neutral stand-in satisfying EvalContext.__init__ for request-less evaluation.

        Carries no caller-controlled data; navigator-auth 0.26.0 check_access never reads it.
        """

        def __init__(self) -> None:
            from multidict import CIMultiDict, CIMultiDictProxy

- path: `querysource/interfaces/queries.py`
  lines: 127
  symbol: `AbstractQuery.__init__`
  excerpt: |
                    "QS Error: pass either request= or principal=, not both (ambiguous identity)."

## Notes

It does give a clean owner-only decision, useful as a ceiling.
