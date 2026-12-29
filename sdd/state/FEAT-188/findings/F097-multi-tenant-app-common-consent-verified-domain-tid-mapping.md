---
id: F097
query_id: "Q082"
type: web_research
intent: "Multi-tenant Organizational account: authorization_uri on /common or /organizations, admin consent in the customer tenant, verified-domain requirement for the Application ID URI, mapping tid to a customer"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-005]
---

# F097 — Multi-tenant app: /common, consent, verified domain, tid mapping

## Summary

DOCUMENTED: the Power Query page explicitly allows the 401 challenge to name "/common/ if the resource isn't associated with a specific tenant", and the Aad-kind documentation calls https://login.microsoftonline.com/common/oauth2/authorize the value most connectors can hardcode; the resource registration should use "Accounts in any organizational directory" for "publicly accessible, multitenant services". /organizations is not mentioned in any Power Query page (UNVERIFIED there; Entra documents it as the work-and-school-only sibling of /common). DOCUMENTED (Entra): an application "must be represented in the user's tenant" — a service principal for the resource API has to exist in each customer tenant, otherwise sign-in fails with AADSTS500011 (resource principal not found, "hasn't been installed by the administrator of the tenant or consented to by any user"); pre-authorising the Power Query clients removes the consent prompt but tenants that block user consent still show "Need admin approval". DOCUMENTED: a domain-based Application ID URI must use a verified custom domain (or the initial onmicrosoft.com domain) of the tenant that owns the registration (patterns such as https://<string>.<verifiedCustomDomain>), and for multitenant apps it must be globally unique. DOCUMENTED: the Power BI service states "the data source must be in the same tenant as the Power BI service. Currently, multitenant connection scenarios aren't supported with OAuth2" — with /common the customer signs in to their own tenant, so the token's tid equals the customer's Power BI tenant, which is consistent with that rule, but no source confirms a third-party multi-tenant OData resource refreshing in the Service (UNVERIFIED). DOCUMENTED: the API must validate tid and use tid (+ oid) as the key for customer mapping, never email/upn.

## Citations

- url: https://learn.microsoft.com/en-us/power-query/connectorauthentication
  title: "Authentication in desktop apps (Power Query)"
  kind: primary
  excerpt: |
    "This response should include the tenant to sign into, or /common/ if the resource isn't associated with a specific tenant."
    "If these client IDs don't exist in your tenant, you need to create new App Registrations for them."

- url: https://learn.microsoft.com/en-us/power-query/configure-microsoft-entra-for-connector
  title: "Quickstart: Configuring Microsoft Entra for a custom connector"
  kind: primary
  excerpt: |
    "Select Accounts in any organizational directory for publicly accessible, multitenant services."
    "Most connectors can hardcode this value to https://login.microsoftonline.com/common/oauth2/authorize, but it can also be determined dynamically if your service supports Azure B2B/Guest Accounts."
    "A user might receive this error ... if your Resource Application requires admin-restricted permissions or the user's tenant prevents nonadmin users from consenting to new application permission requests."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/howto-convert-app-to-be-multi-tenant
  title: "Convert single-tenant app to multitenant on Microsoft Entra ID"
  kind: primary
  excerpt: |
    "The App ID URI for single tenant apps can be globally unique within that tenant. In contrast, for multitenant apps it must be globally unique across all tenants".
    "For a user to sign in to an application in Microsoft Entra ID, the application must be represented in the user's tenant."
    "After the admin consents and the service principal is created in the customer's tenant, subsequent sign-in requests don't need the prompt=consent parameter."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/identifier-uri-restrictions
  title: "Restrictions on identifier URIs of Microsoft Entra applications"
  kind: primary
  excerpt: |
    Supported formats include api://<appId>, https://<tenantInitialDomain>.onmicrosoft.com/<string>, https://<verifiedCustomDomain>/<string>, https://<string>.<verifiedCustomDomain>.
    "If you use a string value, it must use either a verified custom domain or initial domain of your tenant." "The application ID URI value must not end with a slash "/" character."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/reference-error-codes
  title: "Microsoft Entra authentication and authorization error codes"
  kind: primary
  excerpt: |
    AADSTS500011: "InvalidResourceServicePrincipalNotFound - The resource principal named {name} wasn't found in the tenant named {tenant}. This can happen if the application hasn't been installed by the administrator of the tenant or consented to by any user in the tenant. You might have sent your authentication request to the wrong tenant."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/v2-admin-consent
  title: "Admin consent on the Microsoft identity platform"
  kind: primary
  excerpt: |
    Admin consent endpoint: https://login.microsoftonline.com/{tenant}/v2.0/adminconsent?client_id=...&scope=...&redirect_uri=...&state=... ("redirect the user to the Microsoft identity platform admin consent endpoint").

- url: https://learn.microsoft.com/en-us/entra/identity-platform/app-objects-and-service-principals
  title: "Application and service principal objects in Microsoft Entra ID"
  kind: primary
  excerpt: |
    "A service principal is created in each tenant where the application is used and references the globally unique app object." "You can also create service principal objects in a tenant using Azure PowerShell, Azure CLI, Microsoft Graph, and other tools."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/refresh-troubleshooting-refresh-scenarios
  title: "Troubleshoot refresh scenarios (Power BI)"
  kind: primary
  excerpt: |
    "If you want to connect to a data source from the Power BI service by using OAuth2, the data source must be in the same tenant as the Power BI service. Currently, multitenant connection scenarios aren't supported with OAuth2."

- url: https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation
  title: "Secure applications and APIs by validating claims"
  kind: primary
  excerpt: |
    "Always check that the tid in a token matches the tenant ID used to store data with the application." "use the immutable claim values tid and oid as a combined key". "Never use claims like email, preferred_username or unique_name to store or determine whether the user in an access token should have access to data."

## Notes

- Onboarding step implied by the documents for each customer tenant: an admin of the customer tenant provisions the provider's resource app (admin-consent URL with the resource app's client_id, or New-MgServicePrincipal / az ad sp create --id <appId>). Pre-authorisation alone does not create the service principal. Whether a first interactive Desktop sign-in by a normal user can create it (user consent allowed, pre-authorised client) is UNVERIFIED — test with a second tenant.
- The "same tenant as the Power BI service" sentence sits in a paragraph about SharePoint Online; its exact scope for third-party resources is not spelled out. Reading used here: the identity that signs the credential in the Service must come from the Service's own tenant; that is satisfied by multi-tenant + /common and violated by B2B guests of the provider tenant (FY-006).
- Verified domain: the https://api.<provider-domain> host must be a verified custom domain of the provider (publisher) tenant, not of the customer tenant; a per-customer vanity host under a customer-owned domain cannot be added to the provider's registration.
- tid -> customer mapping should be an explicit allow-list table (tid, optional group/oid constraints) because a multi-tenant resource otherwise accepts any tenant whose admin provisioned the app. Consider also restricting azp/appid to the Power Query client IDs (FY-010).
- Spike must verify with a second Entra tenant: 401 with /common/oauth2/authorize; Desktop sign-in; the exact error before the service principal exists; then Service credential + scheduled refresh in the customer tenant; and the same with /organizations.
