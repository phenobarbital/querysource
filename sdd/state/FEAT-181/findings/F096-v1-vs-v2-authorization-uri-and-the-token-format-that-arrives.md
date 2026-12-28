---
id: F096
query_id: "Q082"
type: web_research
intent: "v1 (/oauth2/authorize) vs v2 (/oauth2/v2.0/authorize) authorization_uri expected by Power Query; token version issued and the aud/iss formats the API must validate"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-004]
---

# F096 — v1 vs v2 authorization_uri and the token format that arrives

## Summary

DOCUMENTED: every Microsoft example for this flow uses the v1 authorize endpoint ("https://login.microsoftonline.com/<tenant>/oauth2/authorize"): the Power Query connector-authentication page, the Power BI OData troubleshooting page, the Aad-kind samples for custom connectors and the SAP/APIM policy sample; no Microsoft page shows /oauth2/v2.0/authorize for the native OData/Web connectors. OBSERVED: one community walkthrough returns the v2.0 authorize endpoint in the header and reports that Desktop sign-in works; another (FastAPI) uses the v1 path in the header; nobody documents the Service refresh with a v2 URI. DOCUMENTED (Entra): the access-token version is decided by the resource app registration, not by the endpoint the client calls — accessTokenAcceptedVersion/requestedAccessTokenVersion null or 1 gives v1.0 tokens, 2 gives v2.0 tokens, "independent of the endpoint or client used". DOCUMENTED: in v1.0 tokens aud "can be the client ID or the resource URI used in the request" (one of the App ID URIs), the issuer has the form https://sts.windows.net/<tenant-guid>/ and the client is in appid; in v2.0 tokens aud is always the API's client ID (GUID), iss ends in /v2.0 (https://login.microsoftonline.com/<tenant-guid>/v2.0) and the client is in azp. UNVERIFIED: whether Power Query today sends a v1-style "resource=" parameter or a v2 "scope=<resource>/user_impersonation" request, and whether a resource configured for v2.0 tokens still resolves when addressed by its https App ID URI. Recommendation: emit the documented v1 URI, keep the resource app on v1.0 tokens for the spike, and make the validator accept both shapes keyed on the ver claim.

## Citations

- url: https://learn.microsoft.com/en-us/power-query/connectorauthentication
  title: "Authentication in desktop apps (Power Query)"
  kind: primary
  excerpt: |
    WWW-Authenticate: Bearer authorization_uri=https://login.microsoftonline.com/aaaabbbb-0000-cccc-1111-dddd2222eeee/oauth2/authorize

- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication — Aad kind"
  kind: primary
  excerpt: |
    AuthorizationUri: "text value or unary function that returns the Microsoft Entra ID authorization endpoint (example: "https://login.microsoftonline.com/common/oauth2/authorize")."
    Sample comment: // Bearer authorization_uri="https://login.microsoftonline.com/{tenant_guid}/oauth2/authorize"

- url: https://learn.microsoft.com/en-us/entra/identity-platform/reference-app-manifest
  title: "Microsoft Entra app manifest — requestedAccessTokenVersion"
  kind: primary
  excerpt: |
    "Specifies the access token version expected by the resource. This parameter changes the version and format of the JWT produced independent of the endpoint or client used to request the access token."
    "Possible values for requestedAccessTokenVersion are 1, 2, or null. If the value is null, this parameter defaults to 1, which corresponds to the v1.0 endpoint."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens
  title: "Access tokens in the Microsoft identity platform"
  kind: primary
  excerpt: |
    "The Microsoft identity platform supports issuing any token version from any version endpoint. For example, when the value of requestedAccessTokenVersion is 2, a client calling the v1.0 endpoint to get a token for that resource receives a v2.0 access token."
    "When your web app/API is validating a v1.0 token (ver claim ="1.0"), it needs to read the OpenID Connect metadata document from the v1.0 endpoint (https://login.microsoftonline.com/{example-tenant-id}/.well-known/openid-configuration)".

- url: https://learn.microsoft.com/en-us/entra/identity-platform/access-token-claims-reference
  title: "Access token claims reference"
  kind: primary
  excerpt: |
    aud: "In v2.0 tokens, this value is always the client ID of the API. In v1.0 tokens, it can be the client ID or the resource URI used in the request."
    iss: "If the token issued is a v2.0 token (see the ver claim), the URI ends in /v2.0."
    appid: "only present in v1.0 tokens"; azp: "only present in v2.0 tokens ... A replacement for appid."; ver: "either 1.0 or 2.0".

- url: https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation
  title: "Secure applications and APIs by validating claims"
  kind: primary
  excerpt: |
    "For v2.0 tokens, the audience is the client ID of the web API. It's a GUID. For v1.0 tokens, the audience is one of the appID URIs declared in the web API that validates the token. For example, api://{ApplicationID}, or a unique name starting with a domain name (if the domain name is associated with a tenant)."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/signing-key-rollover
  title: "Signing key rollover in the Microsoft identity platform"
  kind: primary
  excerpt: |
    Sample validation parameters: ValidIssuer = "[The issuer for the token goes here, such as https://sts.windows.net/aaaabbbb-0000-cccc-1111-dddd2222eeee/]" (v1.0 issuer form).

- url: https://dev.to/mdesenfants/custom-net-6-odata-service-with-oauth-for-power-query-1f3k
  title: "Custom .NET 6 OData Service with OAuth for Power Query (dev.to)"
  kind: blog
  excerpt: |
    Header used by the author: "Bearer authorization_uri=https://login.microsoftonline.com/{TenantId}/oauth2/v2.0/authorize"; "Once Power BI gets the token, it sends an Authorization: Bearer eyj... token". Audience configured as the verified-domain URL. Only Desktop/Excel described.

- url: https://naveenkannan.dev/posts/fastapi_entraid_redirect/
  title: "Configuring FastAPI for use with PowerBI when using Entra ID for OAuth2"
  kind: blog
  excerpt: |
    401 handler returns 'Bearer authorization_uri="{auth_url}"' with auth_url = "https://login.microsoftonline.com/{TENANT_ID}/oauth2/authorize" (v1 path); Service refresh is not reported as tested. (Details as extracted by the page-fetch tool.)

## Notes

- If the resource app is switched to v2.0 tokens, the aud the API sees becomes the GUID client ID even though Power Query asked for the https URL — the validator must then accept the GUID. Simplest deterministic option: leave requestedAccessTokenVersion null (v1.0) and validate aud == "https://<host>" (accept with and without trailing slash, and the GUID as a second allowed audience).
- The identifier-URI-restrictions page hints that apps configured for v2.0 tokens are treated differently by the URI policy (https://learn.microsoft.com/en-us/entra/identity-platform/identifier-uri-restrictions); not explored further.
- Spike must record from a real Desktop token and a real Service token: ver, aud, iss, appid/azp, scp, tid; and try the v2.0 authorize URL only after the v1 URL works in both hosts.
