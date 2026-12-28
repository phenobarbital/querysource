---
id: FW-016
query_id: Q016
type: wiki_page
lane: wiki
intent: "Spec \"disallow authentication using API keys\": current API-key semantics and restrictions."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-016 — FEAT-138: an API key is a per-request authorization credential, header/query only, deny-by-default, expiring, audited

## Summary

../navigator-auth/sdd/specs/disallow-auth-using-apikeys.spec.md (FEAT-138, approved 2026-12-26, target 0.31.0) defines the API-key rules any OData key path must obey. (1) A key can never be exchanged for a session, cookie or token — `/api/v1/login` refuses it. (2) It is read ONLY from the `X-API-KEY` header or `?apikey=`; "No `?key=` parameter" and "No short-lived session for API-key requests" are recorded decisions. (3) Deny by default: a route accepts keys only if its resolved handler has `__allow_apikeys__ = True`, set by `@allow_apikeys()` or `AllowAPIKeysMixin`; presenting a key on a non-opted route is 403 `apikey_not_allowed` even if a cookie or bearer is also present. (4) Keys expire: `auth.api_keys.duration_days` 90–730 (default 180), `expires_at`; expired → 401 `apikey_expired`; invalid/revoked → 401 `apikey_invalid`; owner disabled → 403 `user_disabled`. (5) Every keyed request is audited (`rule = apikey_usage`) with IP, reverse DNS, user, key id/name, method, path, outcome; key value and query string never written. (6) Keys are created/revoked at `/api/v1/api_keys` (owner or superuser), an endpoint that itself refuses keys; `api_key` is returned once, no rotation or edit. On success the middleware sets `request.user` (`APIKeyUser`), `request["userdata"]`, `request["authenticated"] = True`, `request[AUTH_MECHANISM_KEY] = AUTH_MECHANISM_APIKEY` and never calls `get_session`. The implementation is `APIKeyAuth.auth_middleware` → `_apikey_request` → `authorize` in ../navigator-auth/navigator_auth/backends/api.py.

## Citations

- path: `../navigator-auth/sdd/specs/disallow-auth-using-apikeys.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/disallow-auth-using-apikeys.spec.md`
  score: 0.73
  excerpt: |
    1. An API key can never be exchanged for a session, a cookie or a token: `/api/v1/login` refuses it.
    2. An API key is an **authorization** credential, read only from the `X-API-KEY` header or the
       `?apikey=` query parameter, valid for one request, with nothing written to the session store.
    3. API keys are **denied by default**. A resource accepts them only when it opts in with
       `@allow_apikeys()` (function or class-based view) or `AllowAPIKeysMixin` (class-based view).

- path: `../navigator-auth/sdd/specs/disallow-auth-using-apikeys.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/disallow-auth-using-apikeys.spec.md`
  excerpt: |
    | Route did not opt in | 403 | `apikey_not_allowed` | `API Key: not allowed on this resource` |
    | Key undecodable, no row, or revoked | 401 | `apikey_invalid` | `API Key: Invalid Token` |
    | Key expired | 401 | `apikey_expired` | `API Key expired` |
    | User missing or disabled | 403 | `user_disabled` | `User account is disabled` |

- path: `../navigator-auth/sdd/specs/disallow-auth-using-apikeys.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/disallow-auth-using-apikeys.spec.md`
  excerpt: |
    - OAuth2 access tokens on the bearer branch of `APIKeyAuth` are unchanged (challenge marker, `jti`
      revocation): it is the resource-server path covered by `tests/test_resource_server_bearer.py`.
    - `public.api_keys` and `APIKeyStrategy` / `apikey_middleware` (the unified-middleware path) are unchanged.
    - No `?key=` parameter: `?apikey=` and `X-API-KEY` stay the only carriers (decided, §8).
    - No short-lived session for API-key requests (decided, §8).

- path: `../navigator-auth/sdd/specs/disallow-auth-using-apikeys.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/disallow-auth-using-apikeys.spec.md`
  excerpt: |
    A request that presents an API key on a route that did not opt
    in is refused even when it also carries a cookie or a bearer token: presenting a key is never ignored.
    Routes in the auth exclude list keep skipping the middleware, so a key sent to them is neither used nor
    recorded.

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 353-384
  symbol: `APIKeyAuth._apikey_request`
  wiki_page_id: `navauth::sym:navigator_auth/backends/api.py#APIKeyAuth._apikey_request`
  score: 0.91
  excerpt: |
    if not getattr(request.match_info.handler, "__allow_apikeys__", False):
        outcome = "not_allowed"
        ...
        raise self._refusal(403, "apikey_not_allowed", "API Key: not allowed on this resource")
    ...
    userdata = await self.authorize(request)
    user = await self.create_user(dict(userdata[AUTH_SESSION_OBJECT]))
    ...
    self._set_user_request(request, user, AUTH_MECHANISM_APIKEY)
    request["userdata"] = userdata

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 309-351
  symbol: `APIKeyAuth.auth_middleware`
  wiki_page_id: `navauth::sym:navigator_auth/backends/api.py#APIKeyAuth.auth_middleware`
  excerpt: |
    if "X-API-KEY" in request.headers or "apikey" in request.rel_url.query:
        mech, token = await self.get_payload(request)
        if mech == "api" and token:
            # A key is judged even if an earlier backend authenticated: only open routes skip it.
            earlier = request.pop("authenticated", False)
            if not await self.verify_exceptions(request):
                return await self._apikey_request(request, handler, token)

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 205-262
  symbol: `APIKeyAuth.authorize`
  wiki_page_id: `navauth::sym:navigator_auth/backends/api.py#APIKeyAuth.authorize`
  excerpt: |
    Validate the API key of one request. Writes nothing to the session store.

- path: `../navigator-auth/wiki/users/api-keys.md`
  wiki_page_id: `navauth::file:wiki/users/api-keys.md`
  score: 0.51
  excerpt: |
    Set `AUTH_DEVICE_API_KEY` first: exactly 32 ASCII bytes, shared with no other
    setting. It encrypts the keys, so creating or using one fails without it, and
    changing it invalidates every key already issued. Keys issued before 1.0.0 were
    encrypted with `AUTH_TOKEN_SECRET` and must be created again.

- path: `../navigator-auth/wiki/users/api-keys.md`
  wiki_page_id: `navauth::file:wiki/users/api-keys.md`
  excerpt: |
    from navigator_auth.decorators import AllowAPIKeysMixin, allow_apikeys
    
    @allow_apikeys()
    async def report(request: web.Request) -> web.Response:
        return web.json_response({"user_id": request["userdata"]["user_id"]})

- path: `../navigator-auth/sdd/tasks/index/disallow-auth-using-apikeys.json`
  wiki_page_id: `navauth::file:sdd/tasks/index/disallow-auth-using-apikeys.json`
  score: 0.04
  excerpt: |
    TASK-342 … TASK-351, all with status "pending" in the indexed snapshot

## Notes

- Hard constraint vs brief §4.2: Power BI "Web API" credential is expected to arrive as `Authorization: Basic` (key as password). navigator-auth will not see that as an API key. Options the proposal must weigh: (a) a QuerySource-side shim that translates Basic-password → `X-API-KEY` before the auth middleware (touches the "only carriers" decision and the audit attribution), (b) have users set `ApiKeyName` so OData.Feed sends the key as a query parameter named `apikey` — allowed by navigator-auth but explicitly rejected by QuerySource's own service route today (FW-008) and leaks into URLs/logs, (c) a navigator-auth change (new spec).
- Brief §4.2 asks for "rotation": the spec defers "key rotation and duration changes on an existing key — a new key is created instead"; minimum lifetime is 90 days, max 730 → scheduled Power BI refreshes break at expiry unless the key is replaced in the dataset credentials.
- Brief says "one key per client or workspace": keys belong to a USER (`user_id`), and the owner's groups/roles/programs drive PBAC. A per-client key therefore requires a per-client service user.
- State of delivery: the task index and TASK-343 (still under `tasks/active/`) say "pending", but the wiki shows the implemented symbols (`APIKeyAuth.authorize`, `_apikey_request`, `_record_usage`) and QuerySource commit 62850062 consumes them; the wiki also says "Keys issued before 1.0.0", so the feature shipped in navigator-auth 1.0 rather than the spec's "Target version 0.31.0". The SDD index is stale, not the code.
- `allow_apikeys` / `AllowAPIKeysMixin` have no symbol page in the wiki (`symbols lookup` returned no hits); their location `navigator_auth/decorators.py` is taken from the spec and the user wiki page, line numbers unknown.
- The spec page is truncated after Module 2; Modules 3-8, acceptance criteria and §8 decisions were not seen.
- [cross-lane: type=grep, intent=def allow_apikeys|class AllowAPIKeysMixin in ../navigator-auth/navigator_auth/decorators.py to confirm lines]
- [cross-lane: type=web, intent=OData.Feed ApiKeyName option: exact transport of the Web API key (query parameter name vs header) in Desktop and in Service refresh]
