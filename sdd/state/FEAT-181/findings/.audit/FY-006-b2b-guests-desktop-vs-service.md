---
id: FY-006
query_id: Q082
type: web_research
intent: "B2B guests of the provider tenant: sign-in from Power BI Desktop and credential configuration in Power BI Service of their own home tenant against a resource in the provider tenant; known failures"
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---
# FY-006 — B2B guests: Desktop sign-in vs credential in their own Power BI Service

## Summary

DOCUMENTED: a tenant-specific authorization_uri is the mechanism Microsoft describes for supporting "Azure B2B/Guest Accounts" in the Aad flow (the service tells Power Query which tenant to sign in to), so a guest of the provider tenant signing in from Desktop/Excel against a 401 challenge naming the provider tenant is the supported shape of the flow; the guest must exist in the provider tenant, otherwise Entra returns AADSTS50020. DOCUMENTED: for the Power BI service, "the data source must be in the same tenant as the Power BI service. Currently, multitenant connection scenarios aren't supported with OAuth2", and the gateway FAQ says cross-tenant Entra access is supported "with the exception of scenarios involving B2B guest users, which are not officially supported". Taken together, a guest configuring the OAuth2 credential in the Power BI Service of their OWN home tenant for a resource whose tokens must come from the PROVIDER tenant is outside what Microsoft documents as supported. OBSERVED: community answers repeat the same-tenant rule for OData + OAuth2 (Business Central) and report guest-owned scheduled refresh failing while on-demand refresh worked (dataflow case), with the workaround of a native member owning the item. UNVERIFIED: no report was found of this exact scenario (third-party OData resource, guest, Service in home tenant) either working or failing with a specific AADSTS code. Practical reading: B2B guest is a Desktop/Excel-only answer (or requires the customer to publish into the PROVIDER's Power BI tenant as a guest); for Service refresh in the customer's tenant use the multi-tenant app (FY-005) or Basic/key (FY-001).

## Citations

- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication — Aad kind samples"
  kind: primary
  excerpt: |
    "In the following case, the data source supports global cloud Microsoft Entra ID using the common tenant (no Azure B2B support)."
    "This dynamic discovery approach allows the connector to support Azure B2B." (authorization URI taken from the WWW-Authenticate header of an unauthenticated request: Bearer authorization_uri="https://login.microsoftonline.com/{tenant_guid}/oauth2/authorize")
- url: https://learn.microsoft.com/en-us/power-bi/connect-data/refresh-troubleshooting-refresh-scenarios
  title: "Troubleshoot refresh scenarios (Power BI)"
  kind: primary
  excerpt: |
    "For refresh to work properly when connecting to an SPO data source by using Microsoft Entra ID OAuth, you must use the same account that you use to sign in to the Power BI service."
    "If you want to connect to a data source from the Power BI service by using OAuth2, the data source must be in the same tenant as the Power BI service. Currently, multitenant connection scenarios aren't supported with OAuth2."
- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-onprem-faq
  title: "On-premises data gateway FAQ"
  kind: primary
  excerpt: |
    "Does the gateway support cross-tenant Microsoft Entra ID access? Cross-tenant access within the same cloud is supported, with the exception of scenarios involving B2B guest users, which are not officially supported."
- url: https://learn.microsoft.com/en-us/entra/identity-platform/reference-error-codes
  title: "Microsoft Entra authentication and authorization error codes"
  kind: primary
  excerpt: |
    AADSTS50020: "UserUnauthorized - ... User account '{email}' from identity provider '{idp}' does not exist in tenant '{tenant}' and cannot access the application '{appid}'({appName}) in that tenant. This account needs to be added as an external user in the tenant first."
- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication — Conditional Access note"
  kind: primary
  excerpt: |
    "The built-in Aad type works around this problem by using a different Microsoft Entra ID client when configuring credentials in the Power BI service." (the token configured in the Service is used from Microsoft's data centre, not from the user's network)
- url: https://learn.microsoft.com/en-us/fabric/enterprise/powerbi/service-admin-entra-b2b
  title: "Distribute Power BI content to external guest users with Microsoft Entra B2B"
  kind: primary
  excerpt: |
    "Another way to share content with external guest users is in-place semantic model sharing with Power BI. This method allows you to share content with external guest users that they can then access in their own home tenant."
    "To invite guest users, you need a Power BI Pro or Premium Per User (PPU) license." Guest must be licensed (Premium capacity, assigned Pro/PPU, or guest's own Pro/PPU).
- url: https://community.fabric.microsoft.com/t5/Service/OData-from-Business-Central-cloud-based-to-Power-BI-Failed-to/m-p/4707742
  title: "OData from Business Central (cloud-based) to Power BI — Failed to update data source credential (Fabric community)"
  kind: community
  excerpt: |
    "For BC Online, Power BI Service only refreshes OData with OAuth2 (Organizational account), and the refresh account must be in the same Entra tenant as Business Central."
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)
- url: https://community.fabric.microsoft.com/discussions/power-bi-web-app/schedule-refersh-fails/4743787
  title: "Schedule Refresh fails (Fabric community, guest user)"
  kind: community
  excerpt: |
    Guest user in another company's tenant: scheduled refresh failed while on-demand refresh worked. Suggested: "If possible, request that a native user in Company B's tenant (not a guest) owns the dataflow and sets up the scheduled refresh."
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

## Notes

- Two different topologies are easy to confuse: (a) guest works INSIDE the provider's Power BI tenant (reports live with the provider; standard B2B content distribution, licensing per the B2B article); (b) guest builds in THEIR OWN tenant and only the data source lives with the provider. The brief needs (b); only (a) and the Desktop half of (b) are documented.
- Why (b) is expected to fail in the Service: the 401 challenge names the provider tenant; the Service-side client (b52893c8-...) would have to obtain and silently renew a token from a tenant other than the one the Power BI service belongs to — the sentence quoted above says this is not supported. The exact failure point (credential dialog vs first scheduled refresh) is not documented.
- A tenant-specific authorization_uri and a /common one are mutually exclusive per endpoint. To serve both guests (provider tenant) and multi-tenant customers (own tenant) the service would need two hostnames/paths or a tenant hint — and the App ID URI must match the host in both cases.
- Guests authenticated by email one-time passcode or Microsoft account can sign in interactively in Desktop, but they have no home Power BI Service to publish to (FY-008 d).
- Spike must verify: guest in provider tenant + Desktop (expected OK); same guest publishing to own tenant's Service and editing credentials (record the exact error); guest publishing to the provider tenant's workspace (expected OK).
