---
id: F012
query_id: "Q039"
type: read
intent: "Request gate: per-request authn/authz enforcement and API-key scoping."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-012]
---

# F012 — request_gate: session memoization + one PBAC decision; deny and no-session are both HTTP 404 (never 401)

## Summary

`querysource/auth/request_gate.py` (197 lines) has two functions. `get_request_session` reads `navigator_session.get_session(request, new=False)` and memoizes it in `request['user_session']` (a handler may pre-seed that key — the API-key route does, FC-039). `enforce_request_pbac(request, resource_type, resource_name, action, ...)`: no-op when `app['security']` is absent (PBAC disabled); missing resource name -> 404; no session -> 404 unless `QS_PBAC_ALLOW_SESSIONLESS_AUTHZ` and navigator-auth stamped `request[AUTHZ_BACKEND_KEY]`, in which case it evaluates a synthetic identity (`authz:<backend>`, groups `authorized` + backend); then `build_eval_context` + `evaluate(evaluator, ctx, resource_type, resource_name, action)`; deny -> `web.HTTPNotFound`. It contains NO API-key logic and no authentication: authn is the navigator-auth middleware.

## Citations

- path: `querysource/auth/request_gate.py`
  lines: 27-62
  symbol: `get_request_session`
  excerpt: |
        cached = request.get('user_session', _SESSION_UNSET)
        if cached is not _SESSION_UNSET:
            return cached
        getter = session_getter if session_getter is not None else get_session
        try:
            session = await getter(request, new=False)
        except RuntimeError:
            logger.error('QS: User Session system is not installed.')
            session = None
        request['user_session'] = session
    # (excerpt = lines 52-61)

- path: `querysource/auth/request_gate.py`
  lines: 65-74
  symbol: `enforce_request_pbac`
  excerpt: |
    async def enforce_request_pbac(
        request: web.Request,
        resource_type: Any,
        resource_name: str,
        action: str,
        *,
        logger: logging.Logger,
        session_resolver: SessionResolver | None = None,
        allow_sessionless: bool | None = None,
    ) -> None:

- path: `querysource/auth/request_gate.py`
  lines: 97-99
  symbol: `enforce_request_pbac (PBAC disabled fast path)`
  excerpt: |
        guardian = request.app.get('security')
        if guardian is None:
            return  # PBAC disabled — fast-path no-op

- path: `querysource/auth/request_gate.py`
  lines: 132-144
  symbol: `enforce_request_pbac (sessionless authz identity)`
  excerpt: |
                except ImportError:
                    AUTHZ_BACKEND_KEY = 'authz_backend'
                authz_backend = request.get(AUTHZ_BACKEND_KEY)
                if authz_backend:
                    backend = str(authz_backend)
                    authz_userinfo = {
                        'username': f'authz:{backend}',
                        'groups': ['authorized', backend],
                        'roles': [],
                    }
    # (excerpt = lines 135-144)

- path: `querysource/auth/request_gate.py`
  lines: 153-161
  symbol: `enforce_request_pbac (no session -> 404)`
  excerpt: |
            if authz_userinfo is None:
                # Fail-closed: no session and no sessionless authz → deny
                logger.info(
                    "PBAC denied (no session): %s/%s action=%s",
                    resource_type,
                    resource_name,
                    action,
                )
                raise web.HTTPNotFound()

- path: `querysource/auth/request_gate.py`
  lines: 183-197
  symbol: `enforce_request_pbac (evaluate / deny -> 404)`
  excerpt: |
        ctx = build_eval_context(
            userinfo=userinfo, user=user, session=session, request=request,
        )
    
        decision = await evaluate(evaluator, ctx, resource_type, resource_name, action)
        if not decision.allowed:
    # (excerpt = lines 183-188)

## Notes

- For Power BI "Organizational account" the server MUST answer 401 + `WWW-Authenticate` to anonymous requests; today an anonymous request that reaches a QS handler gets 404 from this gate (or whatever navigator-auth's middleware returns first). The OData routes need an explicit 401 challenge step ahead of PBAC.
- PBAC actions seen in QS handlers: `slug:execute`, `slug:list`, `slug:describe`, `slug:describe_raw`, `datasource:use`, `driver:use`, `driver:query`. OData can reuse `slug:list` (service document / $metadata) and `slug:execute` (entity set) without new actions.
- The plan expected "API-key scoping" in this module; it is actually in `querysource/handlers/tenant.py` + `querysource/queries/query_log.py` (FC-039).
