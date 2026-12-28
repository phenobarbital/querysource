---
id: FY-003
query_id: Q082
type: web_research
intent: "Organizational account discovery handshake for a third-party OData service: 401 + WWW-Authenticate, resource/audience requested, scope, first-party client IDs to pre-authorize, app registration shape"
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---
# FY-003 — "Organizational account" handshake, audience, scope and client IDs

## Summary

DOCUMENTED (Power Query): on Sign in, Power Query sends a GET to the entered URL with "Authorization: Bearer" (empty token); the service must answer 401 with "WWW-Authenticate: Bearer authorization_uri=https://login.microsoftonline.com/<tenant>/oauth2/authorize" (tenant id, or /common/ "if the resource isn't associated with a specific tenant"); Power Query then runs the OAuth flow against that URI requesting a resource/audience "equal to the domain of the URL being requested", which must equal the Application ID URI (example: URL https://api.myservice.com/path/to/data/api -> App ID URI https://api.myservice.com). If the service must answer 302 or the App ID URI differs from the URL, Microsoft says a custom connector is required. DOCUMENTED (Power BI troubleshooting page): a two-step variant — a request with no Authorization header should get "Bearer realm=https://login.microsoftonline.com/<tenant id>", and the request carrying "Bearer" should get the authorization_uri header; the app registration needs Application ID = OData service base URI, a user_impersonation scope, and permissions set by the administrator. DOCUMENTED: Power Query requests user_impersonation when no scope is supplied (the native connector supplies none); client IDs are a672d62c-fc7b-4e81-a576-e60dc46e951d (Power Query for Excel — public client, Desktop and the gateway), b52893c8-bc2e-47fc-918b-77022b299bbc (Power BI Data Refresh — confidential client, Power BI service) and 7ab7862c-4c57-491e-8a45-d52a7e023983 (Power Apps and Power Automate — confidential client). OBSERVED: a .NET walkthrough implements both headers (realm on plain 401, authorization_uri otherwise), requires a custom verified domain as App ID URI ("The GUID-based app ID does not work") and pre-authorizes only the Desktop client ID; a community reply states Power Query ignores client_id and scope returned in the header. UNVERIFIED: whether the realm step is still exercised by current builds, and which client ID Fabric Dataflow Gen2 / Power Query Online dataflows use (no document found).

## Citations

- url: https://learn.microsoft.com/en-us/power-query/connectorauthentication
  title: "Authentication in desktop apps — Connecting with Microsoft Entra ID using the Web and OData connectors"
  kind: primary
  excerpt: |
    "Power Query sends a request to the provided URL endpoint with an authorization header with an empty bearer token." (GET ... Authorization: Bearer)
    "The service is then expected to respond with a 401 response with a WWW-Authenticate header indicating the Microsoft Entra ID authorization URI to use. This response should include the tenant to sign into, or /common/ if the resource isn't associated with a specific tenant."
    WWW-Authenticate: Bearer authorization_uri=https://login.microsoftonline.com/aaaabbbb-0000-cccc-1111-dddd2222eeee/oauth2/authorize
- url: https://learn.microsoft.com/en-us/power-query/connectorauthentication
  title: "Authentication in desktop apps — audience and client IDs"
  kind: primary
  excerpt: |
    "Power Query requests a Microsoft Entra ID Resource or Audience value equal to the domain of the URL being requested. ... if accessing https://api.myservice.com/path/to/data/api, Power Query would expect your Application ID URL value to be equal to https://api.myservice.com."
    "If you need more control over the OAuth flow (for example, if your service must respond with a 302 rather than a 401), or if your application's Application ID URL or Microsoft Entra ID Resource value don't match the URL of your service, then you'd need to use a custom connector."
    Client IDs table: a672d62c-... Power Query for Excel "Public client, used in Power BI Desktop and the gateway."; b52893c8-... Power BI Data Refresh "Confidential client, used in Power BI service."; 7ab7862c-4c57-491e-8a45-d52a7e023983 Power Apps and Power Automate.
- url: https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-troubleshoot-odata
  title: "Troubleshooting OData sign-in errors in Power BI Desktop"
  kind: primary
  excerpt: |
    "First Oauth request without any authorization header should send the following header in response: www-authenticate: Bearer realm=https://login.microsoftonline.com/<Your Active Directory Tenant Id>"
    "Redirect request to the service with authorization header set to Bearer should send ...: www-authenticate: Bearer authorization_uri=https://login.microsoftonline.com/<Your Active Directory Tenant Id>/oauth2/authorize"
    App registration: "Application ID is set to the OData service base URI. Scope user_impersonation is defined. The application's permissions are appropriately set by the administrator."
- url: https://learn.microsoft.com/en-us/power-query/configure-microsoft-entra-for-connector
  title: "Quickstart: Configuring Microsoft Entra for a custom connector"
  kind: primary
  excerpt: |
    "Power Query requests the user_impersonation scope if the connector's Aad record doesn't define a Scope field, or the Scope value is null."
    Pre-authorize under Expose an API > Add a client application: a672d62c-fc7b-4e81-a576-e60dc46e951d (Desktop environments) and b52893c8-bc2e-47fc-918b-77022b299bbc (Service environments). "You don't need to specify a Redirect URI value."
    Error if not pre-authorized: "AADSTS650057: Invalid resource. ... Client app ID: a672d62c-fc7b-4e81-a576-e60dc46e951d(Microsoft Power Query for Excel)".
- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication — Aad kind"
  kind: primary
  excerpt: |
    "Connectors that use a Uri based identifier don't need to provide a Resource value. By default, the value is equal to the root path of the connector's Uri parameter. If the data source's Microsoft Entra ID resource is different than the domain value (for example, it uses a GUID), then a Resource value needs to be provided."
- url: https://learn.microsoft.com/en-us/azure/sap/workloads/expose-sap-odata-to-power-query
  title: "Enable SAP Principal Propagation for live OData feeds with Power Query (APIM)"
  kind: primary
  excerpt: |
    "Power Query requires a matching API service URL and Microsoft Entra application ID URL. Configure a custom domain for Azure API Management to meet the requirement."
    Policy: when the Authorization header trimmed equals "Bearer", return 401 with WWW-Authenticate "Bearer authorization_uri=https://login.microsoftonline.com/{{AADTenantId}}/oauth2/authorize?response_type=code%26client_id=a672d62c-fc7b-4e81-a576-e60dc46e951d".
- url: https://dev.to/mdesenfants/custom-net-6-odata-service-with-oauth-for-power-query-1f3k
  title: "Custom .NET 6 OData Service with OAuth for Power Query (dev.to)"
  kind: blog
  excerpt: |
    "Your app service must have a custom verified domain (e.g. no azurewebsites.net subdomains)"; "Power Query also expects the audience to match the URL to the service. The GUID-based app ID does not work."
    Code: on 401 set www-authenticate "Bearer realm=https://login.microsoftonline.com/{TenantId}", otherwise "Bearer authorization_uri=https://login.microsoftonline.com/{TenantId}/oauth2/v2.0/authorize". "The 'localhost' domain is not a supported endpoint".
- url: https://community.fabric.microsoft.com/t5/Power-Query/How-to-Power-Query-with-Excel-and-Organizational-account/m-p/4993066
  title: "How to Power Query with Excel and Organizational account? (Fabric community)"
  kind: community
  excerpt: |
    "Excel's "Organizational account" authentication does not work properly with custom OAuth-protected APIs, especially when the API is running on localhost." The reply also states that Power Query ignores the client_id and scope returned in the WWW-Authenticate header and suggests a custom connector (.mez).
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

## Notes

- Resource app registration checklist (documented pieces combined): App ID URI = scheme + host of the service URL (no path, no trailing slash); delegated scope named user_impersonation, enabled, consentable by admins and users; pre-authorized clients a672d62c-... and b52893c8-... (add 7ab7862c-... only if Power Apps/Power Automate matter); no redirect URI needed; supported account types single- or multi-tenant per FY-005.
- "Domain of the URL" wording: the docs use host-level examples (https://api.myservice.com). Whether a non-default port or a path prefix (e.g. /odata) changes the requested resource is not documented — spike must log the "resource" value by reading the aud claim of the token received.
- Contradiction between the two Microsoft pages on the number of steps (single 401 with authorization_uri vs realm then authorization_uri). Safe server behaviour: no Authorization header -> 401 + "Bearer realm=<authority>" (optionally also authorization_uri); "Authorization: Bearer" with empty token -> 401 + authorization_uri. Spike must capture the actual sequence from Desktop and from the Service (different client ID).
- The SAP sample appends response_type and client_id to authorization_uri; the community reply says such parameters are ignored. Spike: test the bare URI first.
- Not found in any source: the client ID used by Fabric Dataflow Gen2 / Power Query Online for Organizational account against a third-party resource. Capture azp/appid from a dataflow refresh before promising dataflow support.
