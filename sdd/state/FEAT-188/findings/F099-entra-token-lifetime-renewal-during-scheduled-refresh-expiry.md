---
id: F099
query_id: "Q082"
type: web_research
intent: "Token lifetime and scheduled refresh: how Power BI Service stores and renews the Entra token, long refreshes, credential expiry, Conditional Access / MFA effects"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-007]
---

# F099 — Entra token lifetime, renewal during scheduled refresh, expiry and Conditional Access

## Summary

DOCUMENTED: Entra access tokens for a registered API live a random 60-90 minutes (75 on average) and the API should simply enforce exp; the client renews them with a refresh token whose lifetime is not configurable (90 days for member users and Entra-to-Entra B2B guests on confidential and non-SPA public clients). DOCUMENTED: the Power BI service configures the credential with its own confidential client (Power BI Data Refresh, b52893c8-...), not the Desktop public client, precisely so the stored credential works from Microsoft's data centre under Conditional Access. DOCUMENTED, but inconsistent across pages: the Power BI troubleshooting article says the Entra OAuth token "expires in approximately one hour" and that a load longer than that "can fail with a credentials error" while "Microsoft is investigating a solution that allows the data loading process to refresh the token"; the gateway FAQ and VNet FAQ say "Dataflow Gen2, Semantic models, and data pipelines are able to refresh tokens mid-stream" and that only Dataflow Gen1 through a gateway cannot. DOCUMENTED: refresh duration caps are 2 hours on shared capacity and 5 hours on Premium. NOT DOCUMENTED by Microsoft: a fixed expiry (e.g. "90 days") of an OAuth2 data source credential stored in the Service — the figure appears only in third-party guides and matches the Entra refresh-token lifetime; in practice the credential dies when the refresh token is revoked or lapses (password change, sign-in-frequency or MFA policy, account disabled), after which the owner must re-enter credentials. UNVERIFIED: the exact renewal behaviour for a third-party OData resource during a refresh longer than one hour.

## Citations

- url: https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens
  title: "Access tokens in the Microsoft identity platform"
  kind: primary
  excerpt: |
    "When issued, the Microsoft identity platform assigns a random value ranging between 60-90 minutes (75 minutes on average) as the default lifetime of an access token."
    "When the access token expires, the client must use the refresh token to silently acquire a new refresh token and access token."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens
  title: "Refresh tokens in the Microsoft identity platform"
  kind: primary
  excerpt: |
    "Refresh token lifetime isn't configurable. Microsoft Entra ID determines the lifetime based on the client application type, authentication flow, and whether Microsoft Entra ID can verify upstream credential revocation."
    Table: Member users (excluding email OTP): confidential client 90 days, public client (non-SPA) 90 days, SPA 24 hours; Microsoft Entra-to-Microsoft Entra B2B guests: 90 days.

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/refresh-troubleshooting-refresh-scenarios
  title: "Troubleshoot refresh scenarios — Refresh fails when updating data from sources that use Microsoft Entra ID OAuth"
  kind: primary
  excerpt: |
    "The Microsoft Entra ID OAuth token, used by many different data sources, expires in approximately one hour. Sometimes that token expires before the data finishes loading, since the Power BI service waits for up to two hours when loading data. In that situation, the data loading process can fail with a credentials error."
    "Microsoft is investigating a solution that allows the data loading process to refresh the token and continue."
    "Data refresh can also fail due to expired cached credentials."

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-onprem-faq
  title: "On-premises data gateway FAQ"
  kind: primary
  excerpt: |
    "When you use OAuth2 credentials in Dataflow Gen1, the gateway doesn't support refreshing tokens automatically when access tokens expire. Tokens typically expire 1 hour after the refresh starts ... Dataflow Gen2, Semantic models, and data pipelines are able to refresh tokens mid-stream and should not be impacted due to this."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/refresh-data
  title: "Data refresh in Power BI"
  kind: primary
  excerpt: |
    "Data refreshes must complete in less than two hours on shared capacity. ... On Premium, the maximum refresh duration is five hours, but using XMLA endpoint to refresh data can bypass the five-hour limit."
    "If you want to update the credentials for a semantic model where you are not the semantic model owner, you must first take over the semantic model".

- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication — Conditional Access note"
  kind: primary
  excerpt: |
    "The access token generated by this flow is ultimately used on a different computer (that is, the Power BI service in an Azure data center, not on the company's network) than the one used to originally authenticate ... The built-in Aad type works around this problem by using a different Microsoft Entra ID client when configuring credentials in the Power BI service. This option isn't available to connectors that use the OAuth authentication kind."

- url: https://learn.microsoft.com/en-us/rest/api/power-bi/gateways/update-datasource
  title: "Gateways - Update Datasource (Power BI REST API)"
  kind: primary
  excerpt: |
    "OAuth 2.0 credentials are valid as long as the provided token is valid." (applies to credentials pushed through the REST API with an access token: no refresh token is stored, so they expire with the token)

- url: https://learn.microsoft.com/en-us/data-integration/vnet/overview
  title: "What is a virtual network (VNet) data gateway"
  kind: primary
  excerpt: |
    "When you use OAuth2 credentials, the gateway currently doesn't support refreshing tokens automatically when access tokens expire. Tokens typically expire 1 hour after the refresh starts, but can expire in less than 1 hour, depending on the data source and the tenant policies." (stated for dataflows)

## Notes

- Design consequences for the API: validate exp strictly with small clock skew; never issue or expect a long-lived Entra token; expect the same user (the semantic-model owner) on every scheduled refresh, arriving with azp/appid = b52893c8-bc2e-47fc-918b-77022b299bbc; a paged OData read that runs past one hour may start receiving a NEW token mid-stream — nextLink pages must not be bound to the first token.
- Third-party guides (found via search, not Microsoft) state that OAuth2 credentials in the Service "usually" expire after 90 days; treat as a restatement of the refresh-token lifetime, not a Power BI rule. A refresh token that is used daily is replaced on each use, so a daily schedule should not hit an inactivity limit; this inference is not written down in the Power BI docs.
- Conditional Access in the customer's tenant (MFA, sign-in frequency, location or device compliance) applies to the token for the provider's resource too, because the customer tenant issues it (multi-tenant case). The provider cannot see or relax those policies; a failing refresh will show as a credentials error on the customer side and as no request at all on the provider side.
- A credential pushed with the REST API as a raw access token lasts roughly one hour; do not design onboarding automation around it.
- Spike must verify: a refresh artificially slowed to more than 75 minutes (does a second token arrive mid-refresh?); refresh on day 2 and later without touching credentials; behaviour after the owner changes password or MFA is enforced.
