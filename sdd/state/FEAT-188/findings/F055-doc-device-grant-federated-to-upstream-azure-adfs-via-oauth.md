---
id: F055
query_id: "Q067"
type: read
intent: "Federated device authorization doc (upstream IdP proxy)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-016]
---

# F055 — Doc: device grant federated to upstream Azure/ADFS via OAUTH_UPSTREAM_IDP_BACKENDS; upstream-IdP proxy also exists for authorize

## Summary

The doc is an integration guide for a browser panel using the device grant with PKCE: `POST /oauth2/device_authorization` (public client, no secret, `code_challenge` S256), user verification at `/oauth2/device`, polling `/oauth2/token` with the device-code grant, optional rotating refresh via `OAUTH_DEVICE_REFRESH_CLIENT_ID`. 'Federated' means the verification page can send the user to an upstream IdP listed in `OAUTH_UPSTREAM_IDP_BACKENDS`; in code the device leg is restricted to `azure` and `adfs`, while the authorization-code leg (`_start_upstream_login`) accepts any configured `ExternalAuth` service name (conf comment example: `google,azure`). So navigator-auth can act as an OAuth2 AS whose login is brokered to upstream IdPs — the building block for an identity gateway for customers outside Entra.

## Citations

- path: `../navigator-auth/docs/oauth2_federated_device_authorization.md`
  lines: 13-17
  symbol: `device_authorization request`
  excerpt: |
    POST /oauth2/device_authorization HTTP/1.1
    Host: auth.example.org
    Content-Type: application/x-www-form-urlencoded

    client_id=reports-panel&scope=reports.read&code_challenge=<challenge>&code_challenge_method=S256

- path: `../navigator-auth/docs/oauth2_federated_device_authorization.md`
  lines: 37-41
  symbol: `token polling request`
  excerpt: |
    POST /oauth2/token HTTP/1.1
    Host: auth.example.org
    Content-Type: application/x-www-form-urlencoded

    grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Adevice_code&client_id=reports-panel&device_code=<private-device-code>&code_verifier=<verifier>

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1617-1619
  symbol: `Oauth2Provider._upstream_providers`
  excerpt: |
        def _upstream_providers(self) -> list:
            """Upstream IdP service names offered at the AS login page."""
            return list(OAUTH_UPSTREAM_IDP_BACKENDS or [])

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1635-1640
  symbol: `Oauth2Provider._start_upstream_login`
  excerpt: |
        async def _start_upstream_login(self, request: web.Request, provider: str, data: dict):
            """Park the pending authorize request and detour to an upstream IdP."""
            if provider not in self._upstream_providers():
                return self._error_response(
                    "invalid_request",
                    f"Unknown or disabled login provider '{provider}'.",

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1685-1685
  symbol: `Oauth2Provider._start_device_upstream_login`
  excerpt: |
    if provider not in self._upstream_providers() or provider not in {"azure", "adfs"}:

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1604-1613
  symbol: `Oauth2Provider.PENDING_AUTHORIZE_FIELDS`
  excerpt: |
        PENDING_AUTHORIZE_FIELDS = (
            "client_id",
            "redirect_uri",
            "response_type",
            "scope",
            "state",
            "code_challenge",
            "code_challenge_method",
            "nonce",
            "prompt",

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1076-1079
  symbol: `OAUTH_UPSTREAM_IDP_BACKENDS`
  excerpt: |
    # ExternalAuth service names offered at the AS login page (e.g. "google,azure").
    # Empty (default) keeps the current local-password-only behaviour.
    _oauth_upstream_idp_raw = config.get("OAUTH_UPSTREAM_IDP_BACKENDS", fallback="")
    OAUTH_UPSTREAM_IDP_BACKENDS: list[str] = [s.strip() for s in _oauth_upstream_idp_raw.split(",") if s.strip()]

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1082-1082
  symbol: `OAUTH_UPSTREAM_FLOW_TTL`
  excerpt: |
    OAUTH_UPSTREAM_FLOW_TTL = config.getint("OAUTH_UPSTREAM_FLOW_TTL", fallback=600)

## Notes

- Doc line 75: device-paired access tokens last at most 600 s; the rotating refresh token is stored in Redis up to 30 days.
- The parked authorize request preserves `state`, `code_challenge`, `resource` across the upstream hop.
- The gateway value is for clients that can run OAuth2 against navigator-auth (custom connector, CLI, proxy). Per the brief the native Power BI OData connector only offers Anonymous, Windows, Basic, Web API and Organizational Account — see the cross-lane question in FN-013.
