---
id: F049
query_id: "Q061"
type: grep
intent: "Azure/Entra settings (tenant, authority, multi-tenant, audience)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-010]
---

# F049 — Azure settings: client id/secret, tenant (default `common`), trusted appids — no audience / App ID URI / tenant allow-list setting

## Summary

`navigator_auth/conf.py` exposes `AZURE_ADFS_CLIENT_ID`, `AZURE_ADFS_CLIENT_SECRET`, `AZURE_ADFS_TENANT_ID` (fallback `common` = multi-tenant), `AZURE_ADFS_DOMAIN`, `AZURE_ADFS_SCOPES`, `AZURE_TRUSTED_APPIDS` (extra `appid`/`azp` accepted by `_verify_access_token`), `AZURE_MAPPING`, `AZURE_SESSION_TIMEOUT` (OIDC `max_age`), `AZURE_FLOW_TTL`, `AZURE_LOGIN_PROMPT`, `AZURE_IDENTITY_SCOPES`, plus `AZURE_AD_SERVER` used by the separate ADFS backend. There is no setting for a resource audience / Application ID URI, for accepted tenant ids, for a `tid` -> client mapping, or for an `authorization_uri` to advertise. No setting name contains `ENTRA` or `MSAL`.

## Citations

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 448-448
  symbol: `AZURE_ADFS_CLIENT_ID`
  excerpt: |
    AZURE_ADFS_CLIENT_ID = config.get("AZURE_ADFS_CLIENT_ID")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 449-449
  symbol: `AZURE_ADFS_CLIENT_SECRET`
  excerpt: |
    AZURE_ADFS_CLIENT_SECRET = config.get("AZURE_ADFS_CLIENT_SECRET")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 450-450
  symbol: `AZURE_ADFS_TENANT_ID`
  excerpt: |
    AZURE_ADFS_TENANT_ID = config.get("AZURE_ADFS_TENANT_ID", fallback="common")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 452-452
  symbol: `AZURE_ADFS_DOMAIN`
  excerpt: |
    AZURE_ADFS_DOMAIN = config.get("AZURE_ADFS_DOMAIN", fallback="contoso.onmicrosoft.com")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 455-455
  symbol: `AZURE_ADFS_SCOPES`
  excerpt: |
    AZURE_ADFS_SCOPES = [e.strip() for e in list(config.get("AZURE_ADFS_SCOPES", fallback="").split(","))]

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 459-459
  symbol: `AZURE_TRUSTED_APPIDS`
  excerpt: |
    AZURE_TRUSTED_APPIDS = [e.strip() for e in config.get("AZURE_TRUSTED_APPIDS", fallback="").split(",") if e.strip()]

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 487-487
  symbol: `AZURE_MAPPING`
  excerpt: |
    AZURE_MAPPING = azure_mapping

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 521-521
  symbol: `AZURE_AD_SERVER`
  excerpt: |
    AZURE_AD_SERVER = config.get("AZURE_AD_SERVER", fallback="login.microsoftonline.com")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 527-527
  symbol: `AZURE_SESSION_TIMEOUT`
  excerpt: |
    AZURE_SESSION_TIMEOUT = config.getint("AZURE_SESSION_TIMEOUT", fallback=120)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 534-534
  symbol: `AZURE_FLOW_TTL`
  excerpt: |
    AZURE_FLOW_TTL = config.getint("AZURE_FLOW_TTL", fallback=600)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 541-541
  symbol: `AZURE_LOGIN_PROMPT`
  excerpt: |
    AZURE_LOGIN_PROMPT = config.get("AZURE_LOGIN_PROMPT", fallback="").strip() or None

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 662-662
  symbol: `AZURE_IDENTITY_SCOPES`
  excerpt: |
    AZURE_IDENTITY_SCOPES = [s.strip() for s in config.get("AZURE_IDENTITY_SCOPES", fallback="User.Read").split(",")]

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 435-435
  symbol: `AUTH_TOKEN_ISSUER`
  excerpt: |
    AUTH_TOKEN_ISSUER = config.get("AUTH_TOKEN_ISSUER", fallback="urn:Navigator")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 439-439
  symbol: `AUTH_DEVICE_API_KEY`
  excerpt: |
    AUTH_DEVICE_API_KEY = config.get("AUTH_DEVICE_API_KEY")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 214-216
  symbol: `AUTHENTICATION_BACKENDS`
  excerpt: |
    AUTHENTICATION_BACKENDS = tuple(
        e.strip() for e in config.get("AUTHENTICATION_BACKENDS", fallback="").split(",") if e.strip()
    )

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1038-1038
  symbol: `AUTH_ISSUER_URL`
  excerpt: |
    AUTH_ISSUER_URL = config.get("AUTH_ISSUER_URL", fallback="")

## Notes

- New settings FEAT-188 will need (names for the spec to decide): resource audience(s) (App ID URI and client-id GUID), allowed `appid`s (Power Query `a672d62c-...`, `b52893c8-...`), allowed tenants / `tid` -> client map, authorization URI for the challenge.
- `AZURE_TRUSTED_APPIDS` already models 'which calling applications do we trust' and could carry the Power Query client ids.
- Other relevant conf is cited in FN-011 (`TOKEN_EXCHANGE_*`), FN-016 (`OAUTH_UPSTREAM_*`), FN-021 (`OAUTH_*`).
