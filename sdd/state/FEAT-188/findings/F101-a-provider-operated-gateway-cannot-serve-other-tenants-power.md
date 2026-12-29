---
id: F101
query_id: "Q083"
type: web_research
intent: "Whether a provider-operated on-premises data gateway cluster can serve customers in other tenants; gateway tenancy constraints"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-009]
---

# F101 — A provider-operated gateway cannot serve other tenants' Power BI

## Summary

DOCUMENTED: an on-premises data gateway is registered by signing in with a work or school account, "is associated with your Office 365 organization account", its name "must be unique across the tenant", and it is managed "from within the associated service"; gateway admins and connection users are principals of that tenant (the docs tell admins to use "Microsoft Entra security groups in the same tenant"), and tenant-level administration lists "all gateways installed in your enterprise". Personal mode is bound to a single user and "can't be shared with others". DOCUMENTED: the gateway FAQ's only cross-tenant statement is that cross-tenant Entra access "within the same cloud is supported, with the exception of scenarios involving B2B guest users, which are not officially supported" — this concerns the identity used toward data sources, not lending a gateway to another tenant's Power BI. NOT DOCUMENTED anywhere: a way for a semantic model in tenant B to bind to a gateway cluster registered in tenant A. OBSERVED (community): answers consistently describe gateways as tenant-scoped, recommend one gateway per tenant, and say external (guest) users can use a shared gateway only inside the host tenant, not from their own tenant. Conclusion: a provider-run cluster only serves content published in the PROVIDER's Power BI tenant (e.g. customers as B2B guests consuming provider-hosted reports); for models in the customer's tenant the gateway must be installed and registered by the customer. UNVERIFIED: whether the provider could operate, as a managed service, a gateway machine that is registered with a customer-tenant account (technically a customer gateway hosted by the provider) — nothing in the docs forbids hosting location, but it needs a customer account and recovery key.

## Citations

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-install
  title: "Install an on-premises data gateway"
  kind: primary
  excerpt: |
    "The gateway is associated with your Office 365 organization account. You manage gateways from within the associated service."
    "Enter a name for the gateway. The name must be unique across the tenant. Also enter a recovery key."
    "For Power BI, it can only be used in the default tenant region."

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-tenant-level-admin
  title: "Tenant-level administration and gateway roles"
  kind: primary
  excerpt: |
    "Turn on Tenant administration to see and manage all gateways installed in your enterprise."
    "If more than 100 users need access, use Microsoft Entra security groups in the same tenant instead of adding each user individually."

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-onprem
  title: "What is an on-premises data gateway?"
  kind: primary
  excerpt: |
    "On-premises data gateway (personal mode): Allows one user to connect to data sources and can't be shared with others. An on-premises data gateway (personal mode) can be used only with Power BI."

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-onprem-faq
  title: "On-premises data gateway FAQ"
  kind: primary
  excerpt: |
    "Does the gateway support cross-tenant Microsoft Entra ID access? Cross-tenant access within the same cloud is supported, with the exception of scenarios involving B2B guest users, which are not officially supported."
    "...they should connect to the portal and the gateway by using the same tenant."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/refresh-data
  title: "Data refresh in Power BI"
  kind: primary
  excerpt: |
    "the semantic model settings page only lets you select an enterprise gateway with a matching data source that you have permission to use." "a semantic model can only use a single gateway connection".

- url: https://community.fabric.microsoft.com/discussions/power-bi-web-app/how-to-register-power-bi-on-prem-data-gateway-servers-with-two-different-tenants/5356557
  title: "How to register Power BI on-prem data gateway servers with two different tenants? (Fabric community)"
  kind: community
  excerpt: |
    Paraphrase of the search summary: on-premises data gateways are tenant-scoped; the supported approach is a separate gateway registered in each tenant with an account of that tenant, on a different machine; the thread quotes the FAQ sentence on cross-tenant access and B2B guests.
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

- url: https://community.fabric.microsoft.com/t5/Service/Are-you-allowed-to-let-clients-external-companies-login-to-your/m-p/3307868
  title: "Are you allowed to let clients/external companies login to your On-Premises Data Gateway? (Fabric community)"
  kind: community
  excerpt: |
    Thread found by search on exactly this question (provider letting client companies use its gateway). The page returned HTTP 403 to automated fetch and its text was NOT read; listed so a human can check the answer.

## Notes

- The search summary attributed to one community answer the sentence "External users can only use the shared gateway in your tenant URL, not within their own tenant"; the specific thread could not be pinned down because the forum blocks automated fetches. Treat as OBSERVED-but-unpinned.
- A single semantic model can bind to only one gateway connection, and mixing a gateway source with cloud sources routes everything through that gateway — a further operational cost of any gateway-based answer.
- The VNet data gateway is likewise created inside the customer's own Azure subscription/VNet and Power BI tenant (FY-008 c); it is not a provider-operated option either.
- Nothing to spike here unless the "managed customer gateway hosted by the provider" variant is seriously considered; in that case verify registration with a customer-tenant account from a provider-hosted VM and who holds the recovery key.
