---
id: F056
query_id: "Q068"
type: read
intent: "API-key management handler (creation, hashing, scopes, rotation)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-017]
---

# F056 — APIKeyHandler: create (PUT/POST) and revoke (DELETE) only; 90-730 day lifetime; key shown once; no scopes, no rotation verb

## Summary

`APIKeyHandler` is a first-party-only CRUD over `auth.api_keys` guarded by `OwnerOrSuperuserGuard` (users manage their own keys, superusers any; a key cannot manage keys). Create accepts only `name` (<=60 chars), `duration_days` (min 90, default 180, max 730) and `user_id`; it returns the `api_key` value once, in the 201 response. The key is `Cipher(AUTH_DEVICE_API_KEY, 'AES').encode({user_id, device_id})` — reversible encryption, not a hash — and is stored in the `api_key` column; `token` holds a `disabled:<random>` placeholder. DELETE sets `revoked = TRUE` (row kept); PATCH is refused (405). There is no scope/permission column and no rotate endpoint: rotation = create a new key + revoke the old one.

## Citations

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 21-25
  symbol: `MIN/DEFAULT/MAX_DURATION_DAYS, _COLUMNS`
  excerpt: |
    MIN_DURATION_DAYS: int = 90
    DEFAULT_DURATION_DAYS: int = 180
    MAX_DURATION_DAYS: int = 730

    _COLUMNS = "device_id, user_id, name, issuer, created_at, updated_at, created_by, revoked, duration_days, expires_at"

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 48-55
  symbol: `APIKey.__post_init__`
  excerpt: |
        def __post_init__(self) -> None:
            super().__post_init__()
            self.issuer = self.issuer or AUTH_DEFAULT_ISSUER
            if not self.token:
                self.token = f"disabled:{secrets.token_urlsafe(32)}"
            if not self.api_key:
                data = {"user_id": self.user_id, "device_id": str(self.device_id)}
                self.api_key = Cipher(_independent_secret("AUTH_DEVICE_API_KEY"), type="AES").encode(json_encoder(data))

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 64-66
  symbol: `APIKeyHandler`
  excerpt: |
    @first_party_only()
    class APIKeyHandler(OwnerOrSuperuserGuard, ModelHandler):
        """CRUD over ``auth.api_keys``. Not marked for API keys: a key cannot manage keys."""

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 127-132
  symbol: `APIKeyHandler.put`
  excerpt: |
            allowed = {"name", "duration_days", "user_id"}
            if not isinstance(body, dict) or not set(body).issubset(allowed):
                self.error(response={"error": "Invalid API key data"}, status=400)
            name = body.get("name")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
                self.error(response={"error": "name must be a non-empty string of at most 60 characters"}, status=400)

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 136-141
  symbol: `APIKeyHandler.put`
  excerpt: |
            days = body.get("duration_days", DEFAULT_DURATION_DAYS)
            if type(days) is not int or not MIN_DURATION_DAYS <= days <= MAX_DURATION_DAYS:
                self.error(
                    response={"error": f"duration_days must be between {MIN_DURATION_DAYS} and {MAX_DURATION_DAYS}"},
                    status=400,
                )

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 178-179
  symbol: `APIKeyHandler.put`
  excerpt: |
            response = redact_rows(dict(row), self.public_columns)
            return self.json_response({**response, "api_key": key.api_key}, status=201)

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 224-230
  symbol: `APIKeyHandler.delete`
  excerpt: |
            updated = await self._fetch(
                "fetch_one",
                f"UPDATE auth.api_keys SET revoked = TRUE, updated_at = now() "
                f"WHERE device_id = $1 AND user_id = $2 RETURNING {_COLUMNS}",
                device_id,
                owner,
            )

- path: `../navigator-auth/navigator_auth/handlers/apikeys.py`
  lines: 235-237
  symbol: `APIKeyHandler.patch`
  excerpt: |
        async def patch(self) -> web.Response:
            """Refuse edits because keys may only be created or revoked."""
            raise web.HTTPMethodNotAllowed("PATCH", ["GET", "HEAD", "PUT", "POST", "DELETE"])

## Notes

- Keys are bound to a USER (`user_id`), not to a tenant/workspace/client. 'One key per client or workspace' (brief §4.2) therefore means one service user per client, or a QuerySource-side mapping keyed on `(user_id, device_id)`.
- The brief asks for hashed keys: not satisfied today (ciphertext stored verbatim, compared constant-time, FN-007).
- Max lifetime is 730 days: credentials stored in Power BI will need renewal inside that window.
