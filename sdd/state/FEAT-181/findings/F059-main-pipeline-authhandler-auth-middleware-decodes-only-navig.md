---
id: F059
query_id: "Q056"
type: read
intent: "Follow-up: how the main AuthHandler.auth_middleware (not UnifiedAuthMiddleware) authenticates a request and builds its 401."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FN-020]
---

# F059 — Main pipeline: AuthHandler._auth_middleware decodes ONLY Navigator JWTs from `Authorization: Bearer`; 401s are JSON {status, reason, code}

## Summary

The pipeline an application gets from `AuthHandler` is `auth_middleware` -> `_auth_middleware`. Excluded routes (`verify_exceptions`: OPTIONS, per-app exclude list, static, system routes, already authenticated) pass through, with a best-effort token decode. Otherwise it calls `self._idp.get_payload` (raises a 400-status `AuthException` for any scheme != `AUTH_DEFAULT_SCHEME`) and `self._idp.decode_token` (Navigator JWT only); every `AuthException` becomes `self.Unauthorized(reason, code=err.code or 'invalid_token')`. With no bearer and `secure_cookies` on, it falls back to the session cookie and raises 401 'There is no Session or Authentication is missing'. `auth_error` builds the response: JSON body `{status, reason, error?, code?}`, default headers plus `X-AUTH-CODE`, mapped to `web.HTTPUnauthorized` for 401. An Entra access token presented here fails `decode_token` -> 401 `invalid_token`.

## Citations

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 2228-2232
  symbol: `AuthHandler._auth_middleware`
  excerpt: |
            if await self.verify_exceptions(request):
                # Still attempt authentication if a token is present,
                # so downstream middlewares (e.g. ABAC) see authenticated=True.
                # An API-key request keeps its identity: a bearer sent along must not replace it.
                if hdrs.AUTHORIZATION in request.headers and request.get(AUTH_MECHANISM_KEY) != AUTH_MECHANISM_APIKEY:

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 2256-2261
  symbol: `AuthHandler._auth_middleware`
  excerpt: |
            try:
                token = await self._idp.get_payload(request)
                _, payload = self._idp.decode_token(code=token)
            except Forbidden as err:
                self.logger.error(f"Auth Middleware: Access Denied: {err}")
                raise self.Unauthorized(reason=err.message) from err

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 2262-2267
  symbol: `AuthHandler._auth_middleware`
  excerpt: |
            except AuthException as err:
                # Any rejected token is a 401, never a server error. The response
                # names the cause in ``code`` (token_expired, invalid_issuer, ...).
                code = err.code or "invalid_token"
                self.logger.error(f"Auth Middleware: {code}: {err}")
                raise self.Unauthorized(reason=err.message, exception=err, code=code) from err

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 2371-2378
  symbol: `AuthHandler._auth_middleware`
  excerpt: |
                elif self.secure_cookies is True:
                    # No bearer token: fall back to the session cookie. This branch
                    # exists precisely for cookie-based sessions (the browser leg of
                    # the OAuth2 flow, e.g. /oauth2/consent), so the cookie must be
                    # honoured -- get_session() ignores it by default.
                    session = await get_session(request, None, new=False, ignore_cookie=False)
                    if not session:
                        raise self.Unauthorized(reason="There is no Session or Authentication is missing")

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1847-1854
  symbol: `AuthHandler.auth_error`
  excerpt: |
            response_obj = {"status": status}
            if exception:
                response_obj["error"] = str(exception)
            # Machine-readable failure id: explicit, else the exception's own.
            code = code or getattr(exception, "code", None)
            if code:
                response_obj["code"] = code
                headers.setdefault("X-AUTH-CODE", code)

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1865-1870
  symbol: `AuthHandler.auth_error`
  excerpt: |
            if status == 400:  # bad request
                obj = web.HTTPBadRequest(**args)
            elif status == 401:  # unauthorized
                obj = web.HTTPUnauthorized(**args)
            elif status == 403:  # forbidden
                obj = web.HTTPForbidden(**args)

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1919-1920
  symbol: `AuthHandler.Unauthorized`
  excerpt: |
        def Unauthorized(self, reason: Union[str, dict], **kwargs) -> web.HTTPError:
            return self.auth_error(reason=reason, **kwargs, status=401)

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1922-1922
  symbol: `AuthHandler.add_exclude_list`
  excerpt: |
        def add_exclude_list(self, path: str, methods: Optional[Iterable[str]] = None) -> None:

- path: `../navigator-auth/navigator_auth/auth.py`
  lines: 1930-1935
  symbol: `AuthHandler.add_exclude_list`
  excerpt: |
            if methods is not None:
                exclude_methods(self.app, path, methods)
                return
            lst: list[str] = self.app[AUTH_EXCLUDE_LIST_KEY]
            if path not in lst:
                lst.append(path)

- path: `../navigator-auth/navigator_auth/backends/abstract.py`
  lines: 465-472
  symbol: `BaseAuthBackend.verify_exceptions`
  excerpt: |
        async def verify_exceptions(self, request: web.Request) -> bool:
            # avoid authorization backend on OPTION method:
            if request.method == hdrs.METH_OPTIONS:
                return True

            # Check for explicit exclude list matches (per-app, not global):
            if is_excluded(request):
                return True

- path: `../navigator-auth/navigator_auth/backends/abstract.py`
  lines: 492-495
  symbol: `BaseAuthBackend.verify_exceptions`
  excerpt: |
            ## Already Authenticated
            if request.get("authenticated", False) is True:
                return True
            return False  # Assuming no authentication match by default

## Notes

- Integration options this implies for an `/odata/` route family: (1) put the routes on the exclude list (`AuthHandler.add_exclude_list(path, methods=None)`, fnmatch globs) and authenticate inside a QuerySource middleware/handler that tries Entra bearer -> API key (header or Basic password) and raises the Power BI challenge itself; or (2) add an Entra-aware backend/strategy to navigator-auth that sets `request['authenticated'] = True` before `_auth_middleware` runs (`verify_exceptions` then short-circuits, abstract.py:493-494).
- `APIKeyAuth.auth_middleware` already uses pattern (2): it authenticates the key, sets the request identity, and the later checks skip (FN-007).
- A 401 raised with its own `WWW-Authenticate` header is preserved (FN-009).
- `AuthHandler.verify_exceptions` is defined at auth.py:2031 (grep anchor; body not read) — the excerpt above is the `BaseAuthBackend` version used by backend middlewares.
- `IdentityProvider.decode_token` is at `backends/idp/__init__.py` L519-604 (wiki symbol lookup; body not read).
[cross-lane: type=read, intent=how QuerySource wires AuthHandler / exclude list / middleware order in its app setup, to choose between options (1) and (2)]
