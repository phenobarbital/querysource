---
id: F100
query_id: "Q083"
type: web_research
intent: "Gateway and alternative options for customers outside Microsoft Entra ID: on-premises gateway (standard/personal), custom connector with OAuth/Key, VNet gateway, External ID/B2B/OTP, API Management or reverse proxy, Fabric options; which give scheduled refresh without a gateway"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-008]
---

# F100 — Options for customers outside Entra ID, and which avoid a gateway

## Summary

Framing fact (DOCUMENTED): the Power BI service cannot be used without a work or school (Entra) account, so a customer truly outside Entra ID can only use Power BI Desktop or Excel; "non-Entra customer with scheduled refresh in the Service" really means "customer whose tenant will not or cannot use its Entra identities against our API". (a) DOCUMENTED: the on-premises data gateway (standard: Windows service, shared, all services; personal: one user, Power BI only, interactive app, import only) is free to install but must be registered with a work/school account of the customer's tenant; with the native OData connector it unlocks the kinds the docs mark "(requires Gateway)", Windows and Basic. (b) DOCUMENTED: a custom connector (.mez/.pq, or signed .pqx trusted by certificate thumbprint) may implement OAuth with arbitrary StartLogin/FinishLogin/Refresh functions against any authorization server (redirect URI https://oauth.powerbi.com/views/oauthredirect.html, PKCE recommended because the connector cannot keep a secret), or Key or UsernamePassword; it loads only in Power Query Desktop and through the on-premises gateway (standard or personal), needs a TestConnection handler, and OAuth through a gateway works only for gateway admins. Device-code flow is not mentioned anywhere in the custom-connector docs (UNVERIFIED, presumed unsupported: the contract is redirect-based). (c) DOCUMENTED: the VNet data gateway is Microsoft-managed, supports OData for semantic models, but is premium-only (Fabric F / Premium P / A4+) and requires an Azure subscription and VNet in the customer's tenant; custom-connector support on it is UNVERIFIED. (d) DOCUMENTED: B2B guests (including email one-time-passcode guests) get an identity in the provider's workforce tenant, which serves Desktop/Excel sign-in but not Service refresh in another tenant (FY-006); External ID external (CIAM) tenants with the Power Query Aad flow are UNVERIFIED. (e) DOCUMENTED: Azure API Management can terminate the Organizational-account handshake (Microsoft's SAP sample) or a subscription key (header Ocp-Apim-Subscription-Key or query parameter subscription-key) but must sit on a custom domain equal to the App ID URI; it adds no credential kind Power BI lacks. (f) DOCUMENTED: Fabric Dataflow Gen2 reads OData with Basic and no gateway, and the Fabric Web API/REST connectors add Service principal and Workspace identity (Entra only). Conclusion: gateway-less scheduled refresh in the Service is possible with Anonymous, Basic (observed; FY-001) and Organizational account (own tenant or multi-tenant); a generic non-Microsoft OAuth2/OIDC login, device flow, and Key auth through a custom connector all require the customer to install and operate a gateway.

## Citations

- url: https://learn.microsoft.com/en-us/power-bi/fundamentals/service-self-service-signup-for-power-bi
  title: "Sign up for or purchase Power BI as an individual"
  kind: primary
  excerpt: |
    "To sign up for the Power BI service, you need a work or school email account. You can't use consumer email accounts (for example, Gmail or Hotmail) directly."

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-install
  title: "Install an on-premises data gateway"
  kind: primary
  excerpt: |
    "You need to sign in with either a work account or a school account. This account is an organization account." "The gateway is associated with your Office 365 organization account."
    Requirements include: installer must be admin of the machine; not on a domain controller; not Server Core or Windows containers; "Don't install a gateway on a computer, like a laptop, that might be turned off".

- url: https://learn.microsoft.com/en-us/data-integration/gateway/service-gateway-onprem-faq
  title: "On-premises data gateway FAQ"
  kind: primary
  excerpt: |
    "Are there any licensing prerequisites required to install gateways? There are no licensing restrictions for installing and registering a gateway."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/service-gateway-personal-mode
  title: "Use personal gateways in Power BI"
  kind: primary
  excerpt: |
    "The on-premises data gateway (personal mode) works only with Power BI." "Each Power BI user can run only one personal mode gateway." "Can personal mode run as a Windows service? No. It's only an interactive application."
    "Personal mode supports only Import semantic models that use scheduled or on-demand refresh."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/service-gateway-custom-connectors
  title: "Use custom data connectors with the on-premises data gateway"
  kind: primary
  excerpt: |
    "If you build reports in Power BI Desktop that use custom data connectors, you can use an on-premises data gateway to refresh those reports in the Power BI service."
    "For custom connectors to work with the on-premises data gateway, they need to implement a TestConnection section". "On the gateway settings page in the Power BI service, select the option to enable using custom connectors with this cluster."

- url: https://learn.microsoft.com/en-us/power-query/startingtodevelopcustomconnectors
  title: "Using the Power Query SDK"
  kind: primary
  excerpt: |
    "Power Query connectors can be loaded into two experiences: On-Premises Data Gateway: Your connector can be loaded through the gateway to be used in the Microsoft Fabric and Microsoft Power BI services. Power Query Desktop: within experiences like Power BI Desktop."

- url: https://learn.microsoft.com/en-us/power-query/handling-gateway-support
  title: "Handling gateway support (TestConnection)"
  kind: primary
  excerpt: |
    "Both Personal and Standard modes of the on-premises data gateway support custom connectors. Both gateway modes support Import. Direct Query is only supported in Standard mode. OAuth for custom connectors through gateways currently supports only gateway admins, not other data source users."

- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication for Power Query connectors"
  kind: primary
  excerpt: |
    Kinds: Anonymous, OAuth (StartLogin, FinishLogin, optional Refresh and Logout), Aad, UsernamePassword, Windows, Key. "The OAuth authentication type allows an extension to implement custom logic for their service."
    "Data Connectors should not use confidential secrets in their OAuth flows, as users may inspect the extension or network traffic to learn the secret. Go to Proof Key for Code Exchange by OAuth Public Clients RFC (also known as PKCE)".

- url: https://learn.microsoft.com/en-us/power-query/samples/github/readme
  title: "GitHub connector sample (custom OAuth flow)"
  kind: primary
  excerpt: |
    "Power BI stores and manages the access_token and refresh_token on your behalf." "To allow Power BI to obtain and use the access_token, you must specify the redirect url as https://oauth.powerbi.com/views/oauthredirect.html."

- url: https://learn.microsoft.com/en-us/power-query/handling-connector-signing
  title: "Handling Power Query connector signing"
  kind: primary
  excerpt: |
    "Signed connectors are a special format of custom connector, a .pqx file instead of a .mez file, that you sign with a certificate. The signer can provide the user or the user's IT department with a thumbprint of the signature, which they can add to the registry to securely indicate trusting a given connector."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-connector-extensibility
  title: "Connector extensibility in Power BI"
  kind: primary
  excerpt: |
    "To use an uncertified custom connector ... adjust your Power BI Desktop security settings to let extensions load without validation or warning." Copy the file (.pq, .pqx, .m, or .mez) into [Documents]\Microsoft Power BI Desktop\Custom Connectors.

- url: https://learn.microsoft.com/en-us/data-integration/vnet/overview
  title: "What is a virtual network (VNet) data gateway"
  kind: primary
  excerpt: |
    "Hardware is fully managed". "VNet data gateway is currently available for P, F, and A4 or higher (A4, A5, A6, and A7) SKUs." "Can be used with public endpoints for Azure, other cloud, and on-premises data sources." Not supported: Power BI dataflows and datamarts.

- url: https://learn.microsoft.com/en-us/data-integration/vnet/use-data-gateways-sources-power-bi
  title: "Use virtual network data gateway and data sources in Power BI"
  kind: primary
  excerpt: |
    "In Power BI, virtual network data gateways require a Power BI Premium capacity license (A4 or higher or any F or P)." The list of sources supported through public endpoints includes "OData".

- url: https://learn.microsoft.com/en-us/entra/external-id/one-time-passcode
  title: "Email one-time passcode authentication (Entra External ID)"
  kind: primary
  excerpt: |
    "The email one-time passcode feature is a way to authenticate B2B collaboration users when they can't be authenticated through other means, such as Microsoft Entra ID, Microsoft account (MSA), or social identity providers." Applies to workforce tenants; turned on by default.

- url: https://learn.microsoft.com/en-us/azure/sap/workloads/expose-sap-odata-to-power-query
  title: "Enable SAP Principal Propagation for live OData feeds with Power Query"
  kind: primary
  excerpt: |
    "The mechanism described in this article uses the standard built-in OData capabilities of Power Query". "If a custom domain for Azure API Management isn't an option for you, use a custom Power Query connector instead."

- url: https://learn.microsoft.com/en-us/azure/api-management/api-management-subscriptions
  title: "Subscriptions in Azure API Management"
  kind: primary
  excerpt: |
    "Add the Ocp-Apim-Subscription-Key HTTP header to the request ... Include the subscription-key query parameter and a valid value in the URL. The query parameter is checked only if the header isn't present." Names can be changed per API.

- url: https://learn.microsoft.com/en-us/azure/api-management/validate-azure-ad-token-policy
  title: "Validate Microsoft Entra token policy (API Management)"
  kind: primary
  excerpt: |
    validate-azure-ad-token takes tenant-id (a tenant, or well-known values such as organizations), optional client-application-ids, audiences and required-claims.

- url: https://learn.microsoft.com/en-us/fabric/data-factory/connector-web-overview
  title: "Web connector overview (Fabric Data Factory)"
  kind: primary
  excerpt: |
    Dataflow Gen2: "Web API: None, On-premises, Virtual network; Web page: On-premises"; authentication: Anonymous, Basic, Organizational account, Service principal, Workspace identity.

- url: https://learn.microsoft.com/en-us/fabric/data-factory/connector-rest-overview
  title: "REST connector overview (Fabric Data Factory)"
  kind: primary
  excerpt: |
    Pipeline copy activity: gateway None / On-premises / Virtual network; authentication Anonymous, Basic, Organizational account, Service principal.

- url: https://learn.microsoft.com/en-us/power-query/connectors/web/web
  title: "Power Query Web connector"
  kind: primary
  excerpt: |
    Web.Contents authentication kinds: Anonymous, Windows, Basic, Web API, Organizational Account, Service Principal. "The service principal authentication type isn't supported when using an on-premises data gateway or a virtual network (VNet) data gateway."

## Notes

Decision table (D = documented, O = observed in community, U = unverified):

| Option | Customer installs / operates | Licence / cost on customer | Credential kinds gained | Service scheduled refresh without gateway |
|---|---|---|---|---|
| Native OData + Organizational account, provider single tenant | nothing | Pro/PPU or capacity | Entra users of provider tenant | yes for provider-tenant users (D); guests from own tenant no (D, FY-006) |
| Native OData + Organizational account, multi-tenant app | nothing; admin provisions the app once | same | Entra users of customer tenant | expected yes (U, FY-005) |
| Native OData + Basic (user + API key) | nothing | same | any non-Entra credential the provider issues | yes (O), docs say "requires Gateway" (FY-001) |
| Native OData + Web API key | nothing | — | key in query string | no: not available in Service (D for Web, O for OData; FY-002) |
| On-premises gateway standard + native OData | Windows server always on, monthly updates, recovery key, gateway admins | gateway free; Pro/PPU or capacity for the model | Basic, Windows (D) | n/a — this is the gateway |
| Gateway personal mode + native OData | interactive app on one user's PC that must be on | free, Power BI only | Basic, Windows for that user (D) | n/a |
| Custom connector (.mez/.pqx) with OAuth to navigator-auth, Key or UsernamePassword | connector file on every Desktop and in the gateway folder; gateway as above; thumbprint or lowered security setting | as above | generic OAuth2 authorization code + PKCE + refresh, Key, user/password (D) | no — gateway mandatory unless Microsoft certifies the connector (D) |
| VNet data gateway | Azure subscription, VNet/subnet delegation | Fabric F / Premium P / A4+ | same kinds as native connector; custom connectors U | Microsoft-managed gateway, but premium only |
| B2B guest / email OTP in provider tenant | nothing | — | Entra guest identity | Desktop/Excel only (D); Service in own tenant no (D) |
| APIM or own reverse proxy | nothing (provider operates it) | provider cost | none new: still Anonymous/Basic/OAuth2 as seen by Power BI | same as the native rows |
| Fabric Dataflow Gen2 / pipeline + OData Basic | nothing | Fabric capacity | Basic, Anonymous, Organizational account (D) | yes (D) |

- "Gateway" in the proposal title therefore has two possible meanings: (1) Microsoft's data gateway, which is always installed and registered in the CUSTOMER tenant and cannot be operated by the provider for them (FY-009); (2) a provider-side API gateway/proxy, which changes nothing about which credential kinds Power BI can send. The only provider-side lever for non-Entra customers without customer-side installs is Basic with provider-issued credentials (API key as password, or a user/password or personal access token minted by the provider's own OAuth2 server out of band, e.g. via its device flow).
- Device flow cannot be driven by Power BI itself (U), but it can be used OUTSIDE Power BI to mint a long-lived, revocable token that the user then pastes as the Basic password — this stays inside documented connector behaviour.
- Certification would lift the gateway requirement for a custom connector but is out of scope per the brief; the certification page (https://learn.microsoft.com/en-us/power-query/connectorcertification) returned HTTP 403 to the fetch tool, so its current terms were not read.
- Spike must verify: Basic + key without gateway in the Service (decides the whole non-Entra story); if it fails, whether personal-mode gateway + native OData + Basic refreshes; and, only if a custom connector is ever considered, that the OAuth kind against the provider's authorization server completes with redirect https://oauth.powerbi.com/views/oauthredirect.html in Desktop and in the gateway data-source dialog.
