---
id: FW-011
query_id: Q011
type: wiki_page
lane: wiki
intent: "AzureAuth.verify_external_token: does the Azure backend validate inbound Bearer tokens (brief §5.7)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-011 — AzureAuth can verify an inbound bearer, but only tokens for ITS client id or for Graph — not a token whose audience is the QuerySource API

## Summary

Yes, navigator-auth's Azure backend validates inbound tokens, but not in the shape Power BI will send. `AzureAuth.verify_external_token(token, token_type="Bearer", id_token=None) -> tuple[dict, TokenResponse]` (../navigator-auth/navigator_auth/backends/azure.py L595-635, FEAT-096) has two paths: with an `id_token` it runs `_verify_id_token` (L538-550: JWKS signature, `aud == AZURE_ADFS_CLIENT_ID`, issuer, exp); without one it runs `_verify_access_token` (L552-593), a "best-effort" path that REQUIRES `aud` to be one of the Graph audiences (`_AZURE_GRAPH_AUDIENCES`) and `appid`/`azp` to be in `_AZURE_TRUSTED_APPIDS`, and tolerates a signature-verification failure because the subsequent Graph `/me` call acts as the liveness check. In both paths the profile is then fetched from `https://graph.microsoft.com/v1.0/me` with the access token, and failure → `InvalidAuth("expired")`. Power BI's "Organizational account" flow sends only an access token whose `aud` is the service's Application ID URI (brief §4.3): that token fails `_verify_access_token` with `wrong_audience`, and it cannot call Graph `/me`. The reusable part is the generic helper underneath, `ExternalAuth._verify_jwt` (FW-013), and `_accepted_id_token_issuers` (L522-536), which already supports multi-tenant aliases.

## Citations

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 595-635
  symbol: `AzureAuth.verify_external_token`
  wiki_page_id: `navauth::sym:navigator_auth/backends/azure.py#AzureAuth.verify_external_token`
  excerpt: |
    """Verify a bearer token was minted for THIS Azure AD application.
    Prefers `id_token` (fully signature/aud/iss verified via JWKS);
    falls back to the weaker access-token-only path
    (`_verify_access_token`) otherwise. Either way, the profile is
    fetched from Graph `/me` with `token` (mirrors `auth_callback`)."""
    if id_token:
        claims = await self._verify_id_token(id_token)
    else:
        claims = await self._verify_access_token(token)

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 552-593
  symbol: `AzureAuth._verify_access_token`
  wiki_page_id: `navauth::sym:navigator_auth/backends/azure.py#AzureAuth._verify_access_token`
  score: 0.12
  excerpt: |
    aud = unverified.get("aud")
    appid = unverified.get("appid") or unverified.get("azp")
    if aud not in _AZURE_GRAPH_AUDIENCES:
        self.logger.warning(f"azure: access-token wrong audience aud={aud!r}")
        raise InvalidAuth("wrong_audience")
    if appid not in _AZURE_TRUSTED_APPIDS:
        self.logger.warning(f"azure: access-token appid/azp not trusted appid={appid!r}")
        raise InvalidAuth("wrong_audience")

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 538-550
  symbol: `AzureAuth._verify_id_token`
  wiki_page_id: `navauth::sym:navigator_auth/backends/azure.py#AzureAuth._verify_id_token`
  score: 0.4
  excerpt: |
    issuers, tenant = self._accepted_id_token_issuers(unverified.get("tid"))
    return await self._verify_jwt(
        id_token,
        audience=AZURE_ADFS_CLIENT_ID,
        issuer=issuers,
        tenant_id=tenant,
    )

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 522-536
  symbol: `AzureAuth._accepted_id_token_issuers`
  wiki_page_id: `navauth::sym:navigator_auth/backends/azure.py#AzureAuth._accepted_id_token_issuers`
  score: 1
  excerpt: |
    tenant = AZURE_ADFS_TENANT_ID
    if tenant in ("common", "organizations", "consumers") and tid:
        tenant = tid
    issuers = [
        f"https://login.microsoftonline.com/{tenant}/v2.0",
        f"https://sts.windows.net/{tenant}/",
    ]
    return issuers, tenant

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 105-115
  symbol: `AzureAuth.configure`
  wiki_page_id: `navauth::sym:navigator_auth/backends/azure.py#AzureAuth.configure`
  score: 0.51
  excerpt: |
    self.authorize_uri = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}/oauth2/v2.0/authorize"  # noqa
    self.userinfo_uri = "https://graph.microsoft.com/v1.0/me"
    self._issuer = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}"
    self._token_uri = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}/oauth2/v2.0/token"  # noqa

- path: `../navigator-auth/sdd/tasks/completed/TASK-049-azure-token-verifier.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-049-azure-token-verifier.md`
  score: 0.54
  excerpt: |
    2. Else the access token must be a JWT: verify signature/`exp` and require
       `aud ∈ {AZURE_ADFS_CLIENT_ID, "https://graph.microsoft.com",
       "00000003-0000-0000-c000-000000000000"}` **and**
       `appid` or `azp == AZURE_ADFS_CLIENT_ID`. Document this as the weaker path

- path: `../navigator-auth/tests/test_azure_token_verifier.py`
  symbol: `test_verify_access_token_ok_with_trusted_appid`
  wiki_page_id: `navauth::sym:tests/test_azure_token_verifier.py#test_verify_access_token_ok_with_trusted_appid`
  score: 0.98
  excerpt: |
    A token minted for a trusted third-party app (AZURE_TRUSTED_APPIDS)

## Notes

- Key gap for FEAT-188: there is no "resource-server" verifier for an Entra access token with a custom audience (Application ID URI) and scope `user_impersonation`; it must be added (new method on `AzureAuth`, or a QuerySource-side verifier built on `_verify_jwt`). Requirements differ from the exchange path: full signature verification must be mandatory (no Graph liveness fallback is possible), `aud` = the API's App ID URI/client id, `scp` must contain the scope, and `appid`/`azp` should be one of the Power Query client ids from the brief.
- The TASK-049 text lists `AZURE_ADFS_CLIENT_ID` among accepted access-token audiences, while the current code excerpt checks only `_AZURE_GRAPH_AUDIENCES`; the contents of that constant were not visible in the wiki.
- The verifier is wired to a session-creating flow (`TokenExchangeAuth`, FW-018) and to `check_credentials`; it is not a per-request middleware.
- Azure access tokens with v1 (`sts.windows.net`) vs v2 issuers are both accepted by `_accepted_id_token_issuers`, which matters for brief Q14 (v1 vs v2 endpoint).
- [cross-lane: type=grep, intent=_AZURE_GRAPH_AUDIENCES|_AZURE_TRUSTED_APPIDS|AZURE_TRUSTED_APPIDS in ../navigator-auth/navigator_auth to read the constants and their conf source]
- [cross-lane: type=web, intent=claims of the access token Power BI Desktop/Service sends to an OData resource (aud, scp, appid, ver) for Organizational account]
