---
id: FY-010
query_id: Q082
type: web_research
intent: "Security guidance for validating Entra access tokens in a non-.NET API: aud, iss, tid, azp/appid, scp, ver; JWKS discovery per tenant vs common; key rollover"
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---
# FY-010 — Validating Entra access tokens in a Python (non-.NET) API

## Summary

DOCUMENTED: only the resource API validates the token, and it must first validate signature and issuer against the OpenID discovery document, then the claims; Microsoft's list of mandatory claim checks is audience, tenant (tid), subject, and actor (client app). aud must match the API: the App ID URI (or client ID) for v1.0 tokens, always the client-ID GUID for v2.0 tokens — reject otherwise. The metadata document to read depends on the token's ver claim: v1.0 tokens use https://login.microsoftonline.com/{tenant}/.well-known/openid-configuration, v2.0 tokens the /v2.0/ variant; iss must match exactly the issuer for the token's tenant (v2.0: https://login.microsoftonline.com/{tenantid}/v2.0; v1.0 sample issuer form: https://sts.windows.net/{tenantid}/). For multi-tenant APIs the tenant-independent metadata (/common/...) returns a templated issuer: substitute the tid being served and compare exactly, and restrict keys by the issuer property of each key in the keys document. DOCUMENTED: authorise the tenant by tid against stored data, the user by tid+oid (never email, preferred_username, unique_name or upn), the delegated permission by scp, and the calling client by appid (v1.0) / azp (v2.0), which "may be used in authorization decisions". DOCUMENTED key handling: tokens are signed with RS256 and identified by kid; keys roll periodically and can roll immediately in an emergency; discover and cache keys per tenant, cache by kid for 24 hours, refresh hourly and on unknown kid. Azure API Management offers the same checks declaratively (validate-azure-ad-token). Nothing here is .NET-specific; Microsoft points to "third-party open-source libraries" for other stacks.

## Citations

- url: https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation
  title: "Secure applications and APIs by validating claims"
  kind: primary
  excerpt: |
    "you must validate the following information in claims: The appropriate audience is specified for the token. The tenant ID of the token matches the ID of the tenant where data is stored. The subject of the token is appropriate. The actor (client app) is authorized."
    "by only checking the tenant ID and the presence of an oid claim, your API could inadvertently authorize all service principals in that tenant in addition to users."
    "Use the scp claim (scope) to validate that the application has permission to perform an operation."
- url: https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation
  title: "Secure applications and APIs by validating claims — identity claims warning"
  kind: primary
  excerpt: |
    "Never use claims like email, preferred_username or unique_name to store or determine whether the user in an access token should have access to data. ... Also don't use the upn claim for authorization."
    "the appid claim (for v1.0 tokens) or the azp claim (for v2.0 tokens) can be used for subject authorization. However ... the application must ensure that the token was issued directly for the application by validating the idtyp optional claim."
- url: https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens
  title: "Access tokens in the Microsoft identity platform — validation"
  kind: primary
  excerpt: |
    "If the application needs to validate an ID token or an access token, it should first validate the signature of the token and the issuer against the values in the OpenID discovery document."
    "When your web app/API is validating a v1.0 token (ver claim ="1.0"), it needs to read the OpenID Connect metadata document from the v1.0 endpoint ... even if the authority configured for your web API is a v2.0 authority."
- url: https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens
  title: "Access tokens — issuer validation for multi-tenant APIs"
  kind: primary
  excerpt: |
    "Microsoft Entra ID has a tenant-independent version of the document available at https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration. This endpoint returns an issuer value https://login.microsoftonline.com/{tenantid}/v2.0."
    "...the application should replace the {tenantid} value in the issuer metadata with the tenant id that is the target of the current request, and then check the exact match. The application should use the issuer property returned from the keys endpoint to restrict the scope of keys."
    Tenant-independent keys: https://login.microsoftonline.com/common/discovery/v2.0/keys
- url: https://learn.microsoft.com/en-us/entra/identity-platform/access-token-claims-reference
  title: "Access token claims reference"
  kind: primary
  excerpt: |
    aud: "This value must be validated, reject the token if the value doesn't match the intended audience."
    iss: "The application can use the GUID portion of the claim to restrict the set of tenants that can sign in to the application, if applicable."
    appid "only present in v1.0 tokens ... may be used in authorization decisions"; azp "only present in v2.0 tokens"; appidacr/azpacr: 0 public client, 1 client secret, 2 certificate; ver "either 1.0 or 2.0".
- url: https://learn.microsoft.com/en-us/entra/identity-platform/signing-key-rollover
  title: "Signing key rollover in the Microsoft identity platform"
  kind: primary
  excerpt: |
    "the Microsoft identity platform's signing key rolls on a periodic basis and, in the case of an emergency, could be rolled over immediately. There's no set or guaranteed time between these key rolls."
    "Even if your application is deployed across multiple tenants, it's recommended to always discover and cache keys independently for each tenant the application serves (using the tenant-specific endpoint)."
    "The time-to-live of keys in the cache should be configured to 24 hours, with refreshes happening every hour." Keys cached individually by kid; refresh on startup, hourly, and when a token is signed with an unknown key.
- url: https://learn.microsoft.com/en-us/entra/identity-platform/howto-convert-app-to-be-multi-tenant
  title: "Convert single-tenant app to multitenant — handle multiple issuer values"
  kind: primary
  excerpt: |
    "The application must validate that the issuer property in the published metadata matches the iss claim in the token, in addition to the usual check that the iss claim in the token contains the tenant ID (tid) claim."
- url: https://learn.microsoft.com/en-us/entra/identity-platform/scenario-protected-web-api-app-configuration
  title: "Protected web API: code configuration"
  kind: primary
  excerpt: |
    Middleware checks listed: "Audience: The token is targeted for the web API. Sub: It was issued for an app that's allowed to call the web API. Issuer: It was issued by a trusted security token service (STS). Expiry: Its lifetime is in range. Signature: It wasn't tampered with."
    accessTokenAcceptedVersion: "If the value is 2, the web API accepts v2.0 tokens. If the value is null, the web API accepts v1.0 tokens."
- url: https://learn.microsoft.com/en-us/azure/api-management/validate-azure-ad-token-policy
  title: "Validate Microsoft Entra token policy (API Management)"
  kind: primary
  excerpt: |
    Policy elements: tenant-id, backend-application-ids, client-application-ids, audiences, required-claims — a declarative equivalent of the same checks if a proxy layer is used.

## Notes

Validation recipe for the OData endpoint (assembled from the documents above; ordering is ours):
1. Parse header without trusting it; require alg RS256 and a kid; reject alg none / HS*.
2. Read unverified tid and ver; require tid to be in the provider's allow-list of customer tenants (single-tenant: equal to the provider tid) BEFORE fetching any metadata, so an attacker cannot make the service fetch arbitrary authorities.
3. Fetch/cache metadata and JWKS per tenant (v1 or v2 document chosen by ver); cache keys by kid, 24 h TTL, hourly refresh, one forced refresh on unknown kid (rate-limited).
4. Verify signature, exp/nbf (small skew), iss exactly equal to the per-tenant issuer for that ver, and that iss contains tid.
5. aud in the configured set: "https://<api-host>" for v1.0 (accept with/without trailing slash), the resource app client-ID GUID for v2.0.
6. scp contains user_impersonation; reject app-only tokens (no scp / idtyp=app) unless a service-principal path is designed on purpose.
7. appid/azp in {a672d62c-fc7b-4e81-a576-e60dc46e951d, b52893c8-bc2e-47fc-918b-77022b299bbc} (plus 7ab7862c-4c57-491e-8a45-d52a7e023983 if Power Apps/Automate are in scope) — optional hardening: it blocks other clients holding user_impersonation, at the price of breaking if Microsoft adds a client (e.g. the unidentified dataflow client, FY-003).
8. Map (tid, oid) -> customer/principal; log tid, oid, appid/azp, ver and uti/jti for audit; never key authorisation on email/upn.

- The v1.0 issuer literal https://sts.windows.net/{tenantid}/ appears in Microsoft's rollover article only inside a sample; always take the authoritative value from the tenant's discovery document rather than hard-coding the pattern.
- Do not accept tokens whose aud is another resource (e.g. Microsoft Graph): Microsoft calls accepting tokens meant for another resource a confused-deputy problem, and Graph tokens cannot be validated by third parties.
- Spike must verify the claims actually present in a Desktop token and a Service token (ver, aud, iss, scp, appid/azp, appidacr/azpacr, tid, oid) and confirm the library chosen for navigator-auth validates RS256 with remote JWKS and exact issuer matching.
