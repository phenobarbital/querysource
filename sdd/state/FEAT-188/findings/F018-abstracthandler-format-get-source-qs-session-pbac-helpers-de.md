---
id: F018
query_id: "Q031"
type: read
intent: "AbstractHandler: format(), auth helpers, common response helpers."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-018]
---

# F018 — AbstractHandler: format(), get_source() -> QS, session + PBAC helpers (deny = 404)

## Summary

`querysource/handlers/abstract.py` (457 lines): `AbstractHandler(navigator.views.BaseHandler)` is the base of every QS handler. `format(request, args, ctype)` negotiates the output format from `Content-Type` then `Accept` (exact-match lookup in `mime_types`), an explicit ctype, or the `queryformat` argument. `get_source(request, slug, conditions, **kwargs)` builds `QS(slug=, conditions=, request=, lazy=False, **kwargs)` (kwargs carry `tenant`, `definition`, `residual`, `driver`). Auth helpers: `_get_user_session` (memoized navigator session), `_enforce_pbac` (delegates to `request_gate.enforce_request_pbac`) and `_enforce_owned_slug` (tenant-aware slug decision on a detached evaluator with a fresh decision cache). Error helpers `NoData`, `NotFound`, `Error`, `Except` build the client-safe JSON error envelope.

## Citations

- path: `querysource/handlers/abstract.py`
  lines: 33-37
  symbol: `AbstractHandler`
  excerpt: |
    class AbstractHandler(BaseHandler):
        # Class-level default so error helpers (Error/critical/Except) can always
        # read ``self.debug`` even if ``post_init`` has not run (e.g. instances
        # built via ``__new__`` in tests). ``post_init`` overrides it per-instance.
        debug: bool = DEBUG

- path: `querysource/handlers/abstract.py`
  lines: 57-87
  symbol: `AbstractHandler.format`
  excerpt: |
            f = None
            try:
                if accept := request.headers.get('Content-Type'):
                    f = mime_types[accept]
                elif accept := request.headers.get('Accept'):
                    f = mime_types[accept]
            except KeyError:
                pass
            if ctype is not None:  # Ctype passed by user:
                if ctype in mime_formats:
    # (excerpt = lines 68-77)

- path: `querysource/handlers/abstract.py`
  lines: 288-309
  symbol: `AbstractHandler.get_source`
  excerpt: |
            try:
                query = QS(
                    slug=slug,
                    conditions=conditions,
                    loop=self._loop,
                    request=request,
                    lazy=False,
                    **kwargs
                )
                return query
    # (excerpt = lines 295-304)

- path: `querysource/handlers/abstract.py`
  lines: 313-333
  symbol: `AbstractHandler._get_user_session`
  excerpt: |
            return await get_request_session(
                request, logger=self.logger, session_getter=get_session,
            )
    # (excerpt = lines 331-333)

- path: `querysource/handlers/abstract.py`
  lines: 335-368
  symbol: `AbstractHandler._enforce_pbac`
  excerpt: |
            await enforce_request_pbac(
                request,
                resource_type,
                resource_name,
                action,
                logger=self.logger,
                session_resolver=self._get_user_session,
                allow_sessionless=QS_PBAC_ALLOW_SESSIONLESS_AUTHZ,
            )
    # (excerpt = lines 360-368)

- path: `querysource/handlers/abstract.py`
  lines: 370-457
  symbol: `AbstractHandler._enforce_owned_slug`
  excerpt: |
            ctx = build_eval_context(
                userinfo=userinfo, user=user, session=session, request=request,
            )
    
            # Evaluate using the detached evaluator with the identity's slug
            decision = await evaluate(detached, ctx, "slug", identity.slug, action)
            if not decision.allowed:
    # (excerpt = lines 443-449)

- path: `querysource/handlers/abstract.py`
  lines: 400-413
  symbol: `AbstractHandler._enforce_owned_slug (sessionless authz)`
  excerpt: |
            if session is None:
                if QS_PBAC_ALLOW_SESSIONLESS_AUTHZ:
                    try:
                        from navigator_auth.conf import AUTHZ_BACKEND_KEY
                    except ImportError:
                        AUTHZ_BACKEND_KEY = 'authz_backend'
                    authz_backend = request.get(AUTHZ_BACKEND_KEY)
                    if authz_backend:
                        backend = str(authz_backend)
                        authz_userinfo = {
    # (excerpt = lines 400-409)

## Notes

- No auth decorators are used on QS handlers: the plan's grep for `@is_authenticated|@user_session|@allowed_*|apikey_required|AuthHandler` (FC-026) finds none; the single decorator in use is navigator-auth's `@allow_apikeys()` (FC-039).
- Error helper line ranges from the wiki outline (bodies not read): `NoData` L89-106, `NotFound` L108-132, `Error` L134-221, `Except` L223-286. The error envelope is QS-specific JSON (`{error, status, error_id, detail}`, see docs/QSURL.md L248-261), not the OData error format `{"error": {"code", "message"}}`.
