---
id: F044
query_id: "Q056"
type: read
intent: "Unified middleware: strategy order, 401 response construction, exclusions."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-005]
---

# F044 — UnifiedAuthMiddleware runs exactly ONE strategy; missing credentials -> 403, never a WWW-Authenticate

## Summary

`UnifiedAuthMiddleware(strategy, user_fn, user_property, protected_routes, exclude_routes)` is a new-style aiohttp middleware wrapping a single `TokenStrategy` — there is no strategy list and therefore no order. Flow: `valid_routes()` bypass (system routes, `exclude_routes` fnmatch, OPTIONS, static prefixes) -> `strategy.extract` -> if `should_enforce`: no token raises `web.HTTPForbidden('Missing credentials')` (403, not 401), else `strategy.validate`, then optional `user_fn(payload, request)` sets `request.user`. It builds no JSON body and no challenge header; whatever `validate()` raises propagates unchanged, so a strategy can attach its own `WWW-Authenticate`.

## Citations

- path: `../navigator-auth/navigator_auth/middlewares/unified.py`
  lines: 44-50
  symbol: `UnifiedAuthMiddleware.__call__`
  excerpt: |
        async def __call__(
            self,
            request: web.Request,
            handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
        ) -> web.StreamResponse:
            if await self.valid_routes(request):
                return await handler(request)

- path: `../navigator-auth/navigator_auth/middlewares/unified.py`
  lines: 52-61
  symbol: `UnifiedAuthMiddleware.__call__`
  excerpt: |
            token, scheme = self.strategy.extract(request)

            if self.strategy.should_enforce(request, self.protected_routes):
                if not token:
                    raise web.HTTPForbidden(reason="Missing credentials")
                payload = await self.strategy.validate(token, scheme, request.app)
                if self._fn:
                    user = await self._fn(payload, request)
                    if not user:
                        raise web.HTTPForbidden(reason="Access Restricted")

- path: `../navigator-auth/navigator_auth/middlewares/unified.py`
  lines: 62-65
  symbol: `UnifiedAuthMiddleware.__call__`
  excerpt: |
                    request[self.user_property] = user
                    request.user = user

            return await handler(self.sanitize(request))

- path: `../navigator-auth/navigator_auth/middlewares/abstract.py`
  lines: 57-66
  symbol: `base_middleware.valid_routes`
  excerpt: |
        async def valid_routes(self, request):
            """
            Avoid Authorization on System Routes.
            """
            request.user = None
            if isinstance(request.match_info.route, SystemRoute):  # eg. 404
                return True
            # avoid authorization on exclude list
            if self.exclude_routes and self.excluding_routes(request):
                return True

- path: `../navigator-auth/navigator_auth/middlewares/abstract.py`
  lines: 67-71
  symbol: `base_middleware.valid_routes`
  excerpt: |
            if request.method == hdrs.METH_OPTIONS:
                return True
            if self.check_static is True:
                return self.static_routes(request)
            return False

## Notes

- For Power BI the no-credential case MUST be a 401 with `WWW-Authenticate: Bearer authorization_uri=...`; with this middleware as-is it is a bare 403. Either the middleware is subclassed, or QuerySource emits the 401 itself.
- `request.user` is reset to `None` in `valid_routes` on every pass (line 61) — relevant if this middleware is stacked after the main `AuthHandler.auth_middleware`.
- This class is separate from the main authentication pipeline (`AuthHandler.auth_middleware` + per-backend `auth_middleware`), documented in FN-020.
