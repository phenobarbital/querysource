---
id: F053
query_id: "Q065"
type: read
intent: "Device authorization grant implementation."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-014]
---

# F053 — RFC 8628 device grant is implemented (pure helpers + /oauth2/device_authorization, /oauth2/device, token polling)

## Summary

`devicecode.py` contains the pure helpers: `generate_user_code` (8 chars, consonant-only alphabet) and `poll_decision` (the RFC 8628 §3.5 state machine returning `slow_down`, `authorization_pending`, `access_denied`, `expired_token`, `approved`). The endpoints live in `Oauth2Provider`: `POST /oauth2/device_authorization`, the verification page `/oauth2/device`, and the `urn:ietf:params:oauth:grant-type:device_code` branch of `/oauth2/token`, with optional PKCE (S256 only). Tunables are the `OAUTH_DEVICE_*` settings.

## Citations

- path: `../navigator-auth/navigator_auth/backends/oauth2/devicecode.py`
  lines: 28-29
  symbol: `DEFAULT_USER_CODE_ALPHABET / DEFAULT_USER_CODE_LENGTH`
  excerpt: |
    DEFAULT_USER_CODE_ALPHABET = "BCDFGHJKLMNPQRSTVWXZ"
    DEFAULT_USER_CODE_LENGTH = 8

- path: `../navigator-auth/navigator_auth/backends/oauth2/devicecode.py`
  lines: 63-67
  symbol: `poll decision constants`
  excerpt: |
    SLOW_DOWN = "slow_down"
    AUTHORIZATION_PENDING = "authorization_pending"
    ACCESS_DENIED = "access_denied"
    EXPIRED_TOKEN = "expired_token"
    APPROVED = "approved"

- path: `../navigator-auth/navigator_auth/backends/oauth2/devicecode.py`
  lines: 95-102
  symbol: `poll_decision`
  excerpt: |
        if now >= dc.expires_at:
            return EXPIRED_TOKEN

        # 2. Terminal status checks (CONSUMED/DENIED) before rate-limit —
        #    these states are irreversible; returning slow_down would be misleading.
        if dc.status == DeviceCodeStatus.CONSUMED:
            # Already exchanged — treat as expired to avoid revealing state.
            return EXPIRED_TOKEN

- path: `../navigator-auth/navigator_auth/backends/oauth2/devicecode.py`
  lines: 109-116
  symbol: `poll_decision`
  excerpt: |
        if dc.last_polled_at is not None:
            elapsed = (now - dc.last_polled_at).total_seconds()
            if elapsed < dc.interval:
                return SLOW_DOWN

        # 4. Non-terminal status-based decisions.
        if dc.status == DeviceCodeStatus.APPROVED:
            return APPROVED

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 502-511
  symbol: `Oauth2Provider.configure (device routes)`
  excerpt: |
            router.add_route(
                "POST",
                self.device_authorization_uri,
                self.device_authorization,
                name="nav_oauth2_device_authorization",
            )
            app[AUTH_EXCLUDE_LIST_KEY].append(self.device_authorization_uri)

            router.add_route("*", self.device_uri, self.device_verification, name="nav_oauth2_device")
            app[AUTH_EXCLUDE_LIST_KEY].append(self.device_uri)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 200-200
  symbol: `DEVICE_CODE_GRANT`
  excerpt: |
    DEVICE_CODE_GRANT: str = "urn:ietf:params:oauth:grant-type:device_code"

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 4087-4087
  symbol: `Oauth2Provider.device_authorization`
  excerpt: |
    async def device_authorization(self, request: web.Request):

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 3409-3409
  symbol: `Oauth2Provider._handle_device_code`
  excerpt: |
    async def _handle_device_code(self, payload, request):

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 4144-4144
  symbol: `device_authorization PKCE check`
  excerpt: |
    "Only code_challenge_method=S256 is supported.",

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1003-1003
  symbol: `OAUTH_DEVICE_CODE_TTL`
  excerpt: |
    OAUTH_DEVICE_CODE_TTL = config.getint("OAUTH_DEVICE_CODE_TTL", fallback=600)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1009-1009
  symbol: `OAUTH_DEVICE_POLL_INTERVAL`
  excerpt: |
    OAUTH_DEVICE_POLL_INTERVAL = config.getint("OAUTH_DEVICE_POLL_INTERVAL", fallback=5)

## Notes

- The request says Power BI users cannot do Device Flow today. The grant exists server-side, but the native OData connector has no device-flow credential kind — it is reachable only from a custom connector or an external gateway/CLI.
