---
id: F061
query_id: "Q058"
type: read
intent: "Follow-up: how a route is marked as reachable with an API key (the 'disallow authentication using API keys' restriction)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FN-022]
---

# F061 — Routes are closed to API keys by default; opt in with @allow_apikeys / AllowAPIKeysMixin / @apikey_required

## Summary

API keys are opt-in per route: `APIKeyAuth._apikey_request` refuses with 403 `apikey_not_allowed` unless `request.match_info.handler.__allow_apikeys__` is truthy. `decorators.allow_apikeys` sets that attribute on a function handler or view class (no wrapper; a decorator stacked on top must use `functools.wraps`), `AllowAPIKeysMixin` does the same for class-based views, and `apikey_required` both marks the handler and REQUIRES a key (401 when none, via `_authorize_apikey` -> `backend.authorize(request)`). A key is judged even when an earlier backend already authenticated the request; only excluded (open) routes skip the check.

## Citations

- path: `../navigator-auth/navigator_auth/decorators.py`
  lines: 667-672
  symbol: `allow_apikeys`
  excerpt: |
    def allow_apikeys(handler: F = None) -> F:
        """Mark a function handler or a class-based view as reachable with an API key.

        Sets ``__allow_apikeys__ = True`` on the handler and returns the handler itself, without a
        wrapper. Usable bare or called, like :func:`allow_anonymous`. A decorator applied on top of it
        must use ``functools.wraps``; one that drops the attribute leaves the route closed to API keys.

- path: `../navigator-auth/navigator_auth/decorators.py`
  lines: 681-685
  symbol: `allow_apikeys`
  excerpt: |
        def _mark(target: F) -> F:
            target.__allow_apikeys__ = True
            return target

        return _mark if handler is None else _mark(handler)

- path: `../navigator-auth/navigator_auth/decorators.py`
  lines: 688-691
  symbol: `AllowAPIKeysMixin`
  excerpt: |
    class AllowAPIKeysMixin:
        """Class-based views inheriting this accept API keys."""

        __allow_apikeys__: bool = True

- path: `../navigator-auth/navigator_auth/decorators.py`
  lines: 702-709
  symbol: `_authorize_apikey`
  excerpt: |
        if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
            return
        headers = {hdrs.CONTENT_TYPE: content_type, hdrs.CONNECTION: "keep-alive"}
        backend = get_auth(request.app).backends.get("APIKeyAuth")
        if backend is None:
            raise web.HTTPBadRequest(reason="API Key Backend Auth is not enabled.", headers=headers)
        try:
            userdata = await backend.authorize(request)

- path: `../navigator-auth/navigator_auth/decorators.py`
  lines: 715-717
  symbol: `_authorize_apikey`
  excerpt: |
        if not userdata:
            raise web.HTTPUnauthorized(reason="Unauthorized: Access Denied to this resource.", headers=headers)
        request["userdata"] = userdata

- path: `../navigator-auth/navigator_auth/decorators.py`
  lines: 720-721
  symbol: `apikey_required`
  excerpt: |
    def apikey_required(content_type: str = "application/json") -> Callable:
        """Allow only API Keys on Request. Implies :func:`allow_apikeys`."""

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 362-366
  symbol: `APIKeyAuth._apikey_request`
  excerpt: |
                if not getattr(request.match_info.handler, "__allow_apikeys__", False):
                    outcome = "not_allowed"
                    # Attribute the refusal to what the key claims; an open route decodes it in authorize().
                    request[_APIKEY_ROW] = {"name": None, **(self._decode_key(token) or {})}
                    raise self._refusal(403, "apikey_not_allowed", "API Key: not allowed on this resource")

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 319-326
  symbol: `APIKeyAuth.auth_middleware`
  excerpt: |
            if "X-API-KEY" in request.headers or "apikey" in request.rel_url.query:
                mech, token = await self.get_payload(request)
                if mech == "api" and token:
                    # A key is judged even if an earlier backend authenticated: only open routes skip it.
                    earlier = request.pop("authenticated", False)
                    if not await self.verify_exceptions(request):
                        return await self._apikey_request(request, handler, token)
                    request["authenticated"] = earlier

## Notes

- The new OData handlers must carry `__allow_apikeys__` (decorator or mixin), or every key is refused before QuerySource code runs.
- `_authorize_apikey` works from handler code on an EXCLUDED route too (it resolves `get_auth(request.app).backends['APIKeyAuth']`), which suits a QuerySource-side OData auth shim. But `authorize()` re-reads the key via `get_payload` (header `X-API-KEY` / `?apikey=`), so a shim that receives the key as a Basic password must inject the header, or navigator-auth needs an explicit token argument on `authorize`.
- The navigator-auth spec `sdd/specs/disallow-auth-using-apikeys.spec.md` is covered by the wiki lane (Q016).
