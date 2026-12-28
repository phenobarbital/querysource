---
id: F040
query_id: "Q052"
type: read
intent: "Azure backend: login flow, authority/tenant config, verify_external_token, audience checks."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-001]
---

# F040 — AzureAuth validates tokens minted for the LOGIN app (and Graph), not for a QuerySource resource API

## Summary

`AzureAuth` (MSAL confidential client, authorization-code login) does have `verify_external_token`, but it is the token-exchange verifier, not a resource-server validator. With an `id_token` it does a full JWKS check with `aud == AZURE_ADFS_CLIENT_ID` and `iss` in {v2 `login.microsoftonline.com/<tid>/v2.0`, v1 `sts.windows.net/<tid>/`}. Without one, `_verify_access_token` only accepts `aud` in {client id, `https://graph.microsoft.com`, Graph GUID} AND `appid`/`azp` in {client id + `AZURE_TRUSTED_APPIDS`}, tolerates a signature failure, and then calls Graph `/me` with the token. A Power BI token (`aud` = Application ID URI such as `https://api.domain`, `appid` = a Power Query first-party id) is rejected as `wrong_audience`; even with `aud` = client-id GUID the Graph `/me` call would fail. `check_credentials` additionally requires an existing `auth.users` row and opens a session.

## Citations

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 108-113
  symbol: `AzureAuth.configure`
  excerpt: |
            self.base_url: str = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}"
            self.authorize_uri = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}/oauth2/v2.0/authorize"  # noqa
            self.userinfo_uri = "https://graph.microsoft.com/v1.0/me"
            # issuer:
            self._issuer = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}"
            self._token_uri = f"https://login.microsoftonline.com/{AZURE_ADFS_TENANT_ID}/oauth2/v2.0/token"  # noqa

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 529-536
  symbol: `AzureAuth._accepted_id_token_issuers`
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
  lines: 544-550
  symbol: `AzureAuth._verify_id_token`
  excerpt: |
            issuers, tenant = self._accepted_id_token_issuers(unverified.get("tid"))
            return await self._verify_jwt(
                id_token,
                audience=AZURE_ADFS_CLIENT_ID,
                issuer=issuers,
                tenant_id=tenant,
            )

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 569-576
  symbol: `AzureAuth._verify_access_token`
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
  lines: 581-588
  symbol: `AzureAuth._verify_access_token`
  excerpt: |
            try:
                await self._verify_jwt(
                    access_token,
                    audience=list(_AZURE_GRAPH_AUDIENCES),
                    issuer=issuers,
                    tenant_id=tenant,
                )
            except InvalidAuth as err:

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 608-611
  symbol: `AzureAuth.verify_external_token`
  excerpt: |
            if id_token:
                claims = await self._verify_id_token(id_token)
            else:
                claims = await self._verify_access_token(token)

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 620-624
  symbol: `AzureAuth.verify_external_token`
  excerpt: |
            try:
                userinfo = await self.get(url=self.userinfo_uri, token=token, token_type=token_type)
            except Exception as err:
                self.logger.warning(f"azure: Graph /me failed during token exchange: {err}")
                raise InvalidAuth("expired") from err

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 639-645
  symbol: `AzureAuth.check_credentials`
  excerpt: |
            token, token_type = self.get_auth(request)
            try:
                data, _normalized = await self.verify_external_token(token, token_type=token_type)
                if not data:
                    return self.auth_error(
                        reason={"message": "Access Denied", "error": "No user information available"}, status=403
                    )

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 500-508
  symbol: `AzureAuth.get_auth`
  excerpt: |
                if "Authorization" in request.headers:
                    try:
                        token_type, token = request.headers.get("Authorization").strip().split(" ", 1)
                    except ValueError as ex:
                        raise AuthException("Invalid authorization Header", status=400) from ex
                else:
                    qs = {key: val for (key, val) in request.rel_url.query.items()}
                    token_type = "Bearer"
                    token = qs.get("token", None)

## Notes

- Lines 588-593 (not excerpted) catch the `InvalidAuth` from `_verify_jwt`, log 'signature not independently verifiable (weaker path...)' and still return the unverified claims.
- Module constants `_AZURE_GRAPH_AUDIENCES` / `_AZURE_TRUSTED_APPIDS` are built at import time from `AZURE_ADFS_CLIENT_ID` and `AZURE_TRUSTED_APPIDS` (seen in the wiki page content of `azure.py`, before line 53; not re-read raw, no line cited).
- Multi-tenant: when `AZURE_ADFS_TENANT_ID` is `common`/`organizations`/`consumers` the accepted issuer is built from the token's OWN `tid` — any tenant is accepted; there is no tenant allow-list and no `tid` -> customer mapping.
- No `scp`/`roles` enforcement (scopes are only copied into `TokenResponse.scopes`), no `user_impersonation` notion, no setting for an App ID URI audience.
- Reusable for FEAT-188: `ExternalAuth._verify_jwt` (FN-002) + `_accepted_id_token_issuers`. A new Entra resource-server validator needs its own audience (App ID URI and/or client-id GUID), `appid` allow-list (Power Query ids), `tid` mapping, and must NOT call Graph.
- `get_auth` reads `Authorization: <scheme> <token>` or `?token=`; any scheme is accepted there.
[cross-lane: type=web_research, intent=confirm whether Power Query requests a v1 token (aud = App ID URI, iss = sts.windows.net) or a v2 token (aud = client-id GUID) for a custom OData resource; both issuer forms are already modelled in _accepted_id_token_issuers]
