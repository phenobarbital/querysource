---
id: F058
query_id: "Q070"
type: grep
intent: "Other IdP backends available for non-Entra customers (Okta/Google/ADFS/SAML) and their verify_external_token support."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-019]
---

# F058 — IdP backends: Azure, ADFS, Google, GitHub, Okta, Odoo, SAML (SP + IdP), plus an OAuth2 AS; only Azure/Google/GitHub verify external tokens

## Summary

Class inventory of `navigator_auth/backends/`: `AzureAuth`, `ADFSAuth`, `GoogleAuth` (all `ExternalAuth`), `OktaAuth`, `GithubAuth`, `OdooAuth` (`OauthAuth`), `SAMLAuth` (SP) and `SAMLIdentityProvider` (navigator-auth acting as a SAML IdP), `Oauth2Provider` (navigator-auth acting as an OAuth2 AS), and the non-IdP backends `BasicAuth`, `PasskeyAuth`, `TokenExchangeAuth`, `APIKeyAuth`, `TokenAuth`, `TrocToken`, `DjangoAuth`, `NoAuth`. `verify_external_token` is implemented only by `AzureAuth` (L595), `GoogleAuth` (L228) and `GithubAuth` (L249); `OktaAuth`, `ADFSAuth`, `OdooAuth` and SAML inherit the `NotImplementedError` default. All of them are interactive-redirect login backends; none validates inbound bearer tokens per request.

## Citations

- path: `../navigator-auth/navigator_auth/backends/okta.py`
  lines: 43-43
  symbol: `OktaAuth`
  excerpt: |
    class OktaAuth(OauthAuth):

- path: `../navigator-auth/navigator_auth/backends/adfs.py`
  lines: 45-45
  symbol: `ADFSAuth`
  excerpt: |
    class ADFSAuth(ExternalAuth):

- path: `../navigator-auth/navigator_auth/backends/google.py`
  lines: 49-49
  symbol: `GoogleAuth`
  excerpt: |
    class GoogleAuth(ExternalAuth):

- path: `../navigator-auth/navigator_auth/backends/github.py`
  lines: 36-36
  symbol: `GithubAuth`
  excerpt: |
    class GithubAuth(OauthAuth):

- path: `../navigator-auth/navigator_auth/backends/odoo.py`
  lines: 43-43
  symbol: `OdooAuth`
  excerpt: |
    class OdooAuth(OauthAuth):

- path: `../navigator-auth/navigator_auth/backends/oauth.py`
  lines: 12-12
  symbol: `OauthAuth`
  excerpt: |
    class OauthAuth(ExternalAuth):

- path: `../navigator-auth/navigator_auth/backends/saml/__init__.py`
  lines: 55-55
  symbol: `SAMLAuth`
  excerpt: |
    class SAMLAuth(AbstractSAMLBackend):

- path: `../navigator-auth/navigator_auth/backends/saml/__init__.py`
  lines: 96-96
  symbol: `SAMLIdentityProvider`
  excerpt: |
    class SAMLIdentityProvider(AbstractSAMLIdentityProvider):

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 389-389
  symbol: `Oauth2Provider`
  excerpt: |
    class Oauth2Provider(BaseAuthBackend):

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 31-31
  symbol: `TokenExchangeAuth`
  excerpt: |
    class TokenExchangeAuth(BasicAuth):

- path: `../navigator-auth/navigator_auth/backends/google.py`
  lines: 244-253
  symbol: `GoogleAuth.verify_external_token`
  excerpt: |
            jwt_candidate = id_token or (token if _looks_like_jwt(token) else None)
            scopes: list = []
            expires_at = None
            if jwt_candidate:
                claims = await self._verify_jwt(
                    jwt_candidate,
                    audience=GOOGLE_CLIENT_ID,
                    issuer=GOOGLE_ID_TOKEN_ISSUERS,
                    jwks_url=GOOGLE_JWKS_URL,
                )

- path: `../navigator-auth/navigator_auth/backends/github.py`
  lines: 255-260
  symbol: `GithubAuth.verify_external_token`
  excerpt: |
            """Verify a GitHub bearer belongs to THIS OAuth app and is live.

            `id_token` is accepted (and ignored) for signature parity with the
            other providers — GitHub has none.
            """
            check = await self._check_app_token(token)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 627-627
  symbol: `OKTA_AUDIENCE`
  excerpt: |
    OKTA_AUDIENCE = config.get("OKTA_AUDIENCE", fallback="api://default")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 495-495
  symbol: `ADFS_AUDIENCE`
  excerpt: |
    ADFS_AUDIENCE = config.get("ADFS_AUDIENCE")

## Notes

- Settings exist for each backend: `OKTA_*` (conf.py:623-627), `ADFS_*` (490-498), `GOOGLE_*` (630-631), `GITHUB_*` (639-641), `SAML_*` (551-619).
- For non-Entra customers the realistic navigator-auth routes are: (a) API key (FN-007/FN-017), (b) OAuth2 AS with upstream-IdP brokering (FN-016/FN-021), (c) partner keys (FN-018).
