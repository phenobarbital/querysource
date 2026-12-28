---
id: F039
query_id: "Q039-F1"
type: read
intent: "Follow-up: where API keys are accepted and scoped to stored queries (TenantQueryHandler.service_query + query_middleware)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FC-039]
---

# F039 — API keys: accepted ONLY as X-API-KEY header, ONLY on @allow_apikeys handlers (/api/v1/service/queries/{slug}), single stored queries, never a session

## Summary

Two pieces implement the API-key boundary. (1) `query_middleware` (`querysource/queries/query_log.py`), installed for the execution handlers listed in `QuerySource.setup`: it raises 403 when `apikey` is in the query string or when an `X-API-KEY` header reaches a handler lacking `__allow_apikeys__`, 401 when the header is duplicated/blank, and always writes a usage/audit record (`querysource.query.usage`: operation, outcome, cache, method, status, duration, slug, tenant, user.id). (2) `TenantQueryHandler.service_query`, decorated with navigator-auth's `@allow_apikeys()` and routed at `/api/v1/service/queries/{slug}`: requires `request[AUTH_MECHANISM_KEY] == AUTH_MECHANISM_APIKEY`, `request['authenticated'] is True`, the header present and `userdata[AUTH_SESSION_OBJECT]['user_id']`; requires PBAC to be configured (`app['security']` and `app['policy_evaluator']`, else 403); then seeds `request['user_session']` from the key's claims (no cookie session is ever created) and delegates to `query()`, where multi-queries are refused for keys (403).

## Citations

- path: `querysource/queries/query_log.py`
  lines: 90-99
  symbol: `query_middleware`
  excerpt: |
    def query_middleware(operations: Mapping[Handler, str]) -> Callable[[web.Request, Handler], Awaitable[web.StreamResponse]]:
        """Observe only registered execution handlers, including their auth failures."""
    
        @web.middleware
        async def observe(request: web.Request, handler: Handler) -> web.StreamResponse:
            """Preserve the response or exception even if telemetry fails."""
            endpoint = request.match_info.handler
            operation = operations.get(endpoint)
            if operation is None:
                return await handler(request)

- path: `querysource/queries/query_log.py`
  lines: 104-112
  symbol: `query_middleware.observe (API-key gate)`
  excerpt: |
                # navigator-auth also supports URL credentials. QS accepts the
                # header only, even when the host omitted the API key backend.
                keys = request.headers.getall("X-API-KEY", [])
                if "apikey" in request.query or (keys and not getattr(endpoint, "__allow_apikeys__", False)):
                    raise web.HTTPForbidden()
                if keys and (len(keys) != 1 or not keys[0].strip()):
                    raise web.HTTPUnauthorized()
                response = await handler(request)
    # (excerpt = lines 105-112)

- path: `querysource/queries/query_log.py`
  lines: 57-64
  symbol: `_finish (usage labels)`
  excerpt: |
    async def _finish(request: web.Request, operation: str, slug: str, status: int, elapsed: float) -> None:
        """Record a bounded metric series and a separate per-query audit record."""
        success = 200 <= status < 400 and not request.get("qs_execution_error")
        labels = {
            "querysource.operation": operation,
            "querysource.outcome": "success" if success else "error",
            "querysource.cache": request.get("qs_cache_status", "unknown"),
        }

- path: `querysource/queries/query_log.py`
  lines: 71-78
  symbol: `_finish (audit fields)`
  excerpt: |
        fields: dict[str, str | int] = {
            "event.name": "querysource.query.usage",
            **labels,
            "http.request.method": request.method,
            "http.response.status_code": status,
            "querysource.duration_ms": round(elapsed * 1000),
            "querysource.slug": slug,
        }

- path: `querysource/handlers/tenant.py`
  lines: 12-13
  symbol: `navigator_auth imports (AUTH_MECHANISM_*, allow_apikeys)`
  excerpt: |
    from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
    from navigator_auth.decorators import allow_apikeys

- path: `querysource/handlers/tenant.py`
  lines: 276-305
  symbol: `TenantQueryHandler.service_query`
  excerpt: |
        @allow_apikeys()
        async def service_query(self, request: web.Request) -> web.StreamResponse:
            """Allow verified API keys only for single stored queries in the default store."""
            keyed = request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY
            if keyed or "X-API-KEY" in request.headers:
                data = request.get("userdata")
                claims = data.get(AUTH_SESSION_OBJECT) if isinstance(data, dict) else None
                if (
                    not keyed
                    or request.get("authenticated") is not True
    # (excerpt = lines 276-285)

- path: `querysource/handlers/tenant.py`
  lines: 291-304
  symbol: `TenantQueryHandler.service_query (PBAC required, session seeding)`
  excerpt: |
                if not slug or slug.startswith(":") or slug.count(":") > 1:
                    raise web.HTTPBadRequest()
                # Only QS reads this request-local mapping. Never load a cookie session
                # or create a navigator-session for a key, even if a cookie was sent.
                request["user_session"] = {
                    "user_id": claims["user_id"],
                    "username": claims.get("username"),
                    "userinfo": claims,  # PostgreSQL credential profile
                    AUTH_SESSION_OBJECT: claims,
                }
    # (excerpt = lines 295-304)

- path: `querysource/handlers/tenant.py`
  lines: 320-333
  symbol: `TenantQueryHandler.query (multi refused for API keys)`
  excerpt: |
                if is_multi:
                    if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
                        raise web.HTTPForbidden()
                    from .multi import QueryHandler
    
                    return await QueryHandler().query(request)
                from .service import QueryService
    
                return await QueryService().query(request)
    # (excerpt = lines 325-333)

- path: `querysource/services.py`
  lines: 406-408
  symbol: `QuerySource.setup (service route)`
  excerpt: |
            # Reserve the literal service route before the generic tenant dispatcher.
            routes.append(self.app.router.add_get("/api/v1/service/queries/{slug}", th.service_query, allow_head=False))
            routes.append(self.app.router.add_post("/api/v1/service/queries/{slug}", th.service_query))

## Notes

- CONFLICT WITH THE BRIEF: Power BI "Web API" credentials are expected to arrive as a Basic password and/or (with `ApiKeyName`) as a QUERY-STRING parameter. QS today hard-rejects `?apikey=` (403) and only reads the `X-API-KEY` header ("navigator-auth also supports URL credentials. QS accepts the header only", L105-106). An OData route needs an explicit adapter (Basic password -> API key verification) or a relaxed, route-scoped rule; this is a security decision, not a refactor [cross-lane: type=external, intent=how OData.Feed sends a Web API key (Authorization header shape vs ApiKeyName query parameter)] [cross-lane: type=codebase-navauth, intent=APIKeyStrategy extraction points (x-api-key header, api_key query) and whether a Basic-password carrier can be verified by the same store].
- "Scoped to stored queries" = per-key PBAC decisions on `slug:execute` over the key's claims (userinfo), evaluated in `_prepare` -> `_enforce_owned_slug` (`querysource/handlers/tenant.py` L200-214); the key->allowed-slugs mapping itself lives in navigator-auth policies/keys.
- Test to mirror: `tests/auth/test_service_apikey.py` ("API-key boundaries with the real navigator-auth middleware and PBAC evaluator", wiki).
- The audit actor is only recorded when `user_id` is numeric (`re.fullmatch(r"[0-9]{1,19}")`, L83): an Entra principal keyed by a GUID `oid` would not be recorded as `user.id`.
