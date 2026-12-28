---
id: F046
query_id: "Q058"
type: read
intent: "API-key backend."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-007]
---

# F046 — APIKeyAuth: X-API-KEY header or ?apikey=, AES-encrypted {user_id, device_id}, opt-in per route, never a login

## Summary

`APIKeyAuth.get_payload` reads the key from the `X-API-KEY` header, else the `apikey` query param; an `Authorization` header is treated as a Bearer JWT (`mech='bearer'`) and any scheme other than `AUTH_DEFAULT_SCHEME` ('Bearer') raises inside the try and degrades to `[None, None]` — so a key in `Authorization: Basic base64(:key)` is NOT accepted. A key is the AES ciphertext (`AUTH_DEVICE_API_KEY`) of `{user_id, device_id}`; `authorize()` decrypts it, loads the live `auth.api_keys` row (`revoked = FALSE`), constant-time compares against the stored `api_key` column, checks `expires_at`, and requires an active user. Keys are refused on any route whose handler lacks `__allow_apikeys__` (403 `apikey_not_allowed`), cannot be used to log in (403 `apikey_login_disabled`), write nothing to the session store, and every use is audited (`_record_usage`).

## Citations

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 92-97
  symbol: `APIKeyAuth.get_payload`
  excerpt: |
                if "X-API-KEY" in request.headers:
                    token = request.headers.get("X-API-KEY")
                    mech = "api"
                elif "apikey" in request.rel_url.query:
                    token = request.rel_url.query["apikey"]
                    mech = "api"

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 98-107
  symbol: `APIKeyAuth.get_payload`
  excerpt: |
                elif "Authorization" in request.headers:
                    # Bearer Token (jwt)
                    try:
                        scheme, token = request.headers.get("Authorization").strip().split(" ", 1)
                        mech = "bearer"
                    except ValueError as ex:
                        raise AuthException("Invalid authorization Header", status=400) from ex
                    if scheme != self.scheme:
                        raise AuthException("Invalid Authorization Scheme", status=400)
                    if ":" in token:

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 173-180
  symbol: `APIKeyAuth._refusal`
  excerpt: |
        def _refusal(status: int, code: str, message: str) -> web.HTTPException:
            """Build the JSON refusal of a presented credential."""
            errors = {401: web.HTTPUnauthorized, 403: web.HTTPForbidden, 503: web.HTTPServiceUnavailable}
            return errors.get(status, web.HTTPUnauthorized)(
                text=json_encoder({"reason": message, "code": code}),
                content_type="application/json",
                headers={"X-AUTH": message},
            )

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 182-188
  symbol: `APIKeyAuth._decode_key`
  excerpt: |
        def _decode_key(self, token: str) -> Optional[dict]:
            """Return {"user_id", "device_id"} from an API key, or None when it is not one."""
            try:
                payload = orjson.loads(self.cipher.decode(token))
                return {"user_id": int(payload["user_id"]), "device_id": str(UUID(str(payload["device_id"])))}
            except Exception:  # pylint: disable=W0703  # attacker-supplied text: any failure means "not a key"
                return None

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 195-200
  symbol: `APIKeyAuth._load_key_row`
  excerpt: |
            live = "" if any_state else " AND revoked = FALSE"
            sql = f"""
             SELECT user_id, name, device_id, api_key, duration_days, expires_at,
                    (expires_at <= now()) AS expired
             FROM auth.api_keys WHERE user_id = $1 AND device_id = $2{live}
            """

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 223-225
  symbol: `APIKeyAuth.authorize`
  excerpt: |
            payload = self._decode_key(token)
            if payload is None:
                raise _coded(InvalidAuth("API Key: Invalid Token", status=401), "apikey_invalid")

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 233-238
  symbol: `APIKeyAuth.authorize`
  excerpt: |
            stored = row.pop("api_key", None) if row else None
            if row is None or (stored and not hmac.compare_digest(stored.encode(), token.encode())):
                raise _coded(InvalidAuth("API Key: Invalid Token", status=401), "apikey_invalid")
            request[_APIKEY_ROW]["name"] = row["name"]
            if row["expired"]:
                raise _coded(AuthExpired("API Key expired", status=401), "apikey_expired")

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 258-262
  symbol: `APIKeyAuth.authorize`
  excerpt: |
            userdata[AUTH_USERID_ATTRIBUTE] = row["user_id"]
            userdata[self.session_key_property] = device_id
            userdata["auth_method"] = "apikey"
            request[AUTH_API_KEY_IDENTITY_KEY] = (int(row["user_id"]), str(row["device_id"]).lower())
            return userdata

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 272-273
  symbol: `APIKeyAuth.authenticate`
  excerpt: |
            if mech == "api":
                raise _coded(InvalidAuth("API Keys cannot be used to log in", status=403), "apikey_login_disabled")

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
  lines: 374-377
  symbol: `APIKeyAuth._apikey_request`
  excerpt: |
                self._set_user_request(request, user, AUTH_MECHANISM_APIKEY)
                request["userdata"] = userdata
                request[self.session_key_property] = userdata[self.session_key_property]
                response = await handler(self.sanitize(request))

## Notes

- Not hashed: the full key is stored in `auth.api_keys.api_key` and compared with `hmac.compare_digest`; identity comes from decrypting the key itself.
- No per-key scopes in navigator-auth: the row has `name`, `duration_days`, `expires_at`, `revoked`. Scoping keys to stored queries is QuerySource-side (commit 62850062). [cross-lane: type=read, intent=querysource/auth/credentials.py + request_gate.py define the per-key slug scope on top of request['api_key_identity'] = (user_id, device_id)]
- Refusals are JSON `{reason, code}` with an `X-AUTH` header and NO `WWW-Authenticate`; codes: `apikey_invalid`, `apikey_expired` (401), `user_disabled`, `apikey_not_allowed` (403), `unavailable` (503).
- Identity is request-scoped: `request.user`, `request['userdata']`, `request[AUTH_API_KEY_IDENTITY_KEY]`, mechanism `AUTH_MECHANISM_APIKEY`.
- To accept Power BI's 'Web API' credential if it arrives as a Basic password, QuerySource needs a shim that runs BEFORE this middleware (rewrite to `X-API-KEY`), or navigator-auth's `get_payload` must learn the Basic form. [cross-lane: type=web_research, intent=confirm how OData.Feed sends a Web API key (header name / Basic password / ApiKeyName query option)]
