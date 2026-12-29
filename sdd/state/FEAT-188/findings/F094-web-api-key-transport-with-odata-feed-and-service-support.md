---
id: F094
query_id: "Q081"
type: web_research
intent: "How the Web API key travels with OData.Feed (Authorization header, scheme, ApiKeyName query parameter) and whether Web API credentials can be set and refreshed in Power BI Service"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-002]
---

# F094 — "Web API" key transport with OData.Feed and Service support

## Summary

DOCUMENTED: for the native functions the key is tied to the ApiKeyName option — OData.Feed and Web.Contents both define ApiKeyName as "the name (not the value) of the key parameter that must be used in the URL", with the value taken from the Web API credential, and the Web.Contents example produces a request to ".../get?api_key=******"; so the documented native transport is a URL query parameter, not an Authorization header. DOCUMENTED: the "Authorization header as if this value were a basic auth password (with no username)" behaviour is described only for the Key authentication kind of custom connectors (Extension.CurrentCredential), not for the native OData.Feed connector. OBSERVED: choosing Web API in the OData connector without ApiKeyName fails with "A web API key can only be specified when a web API key name is provided", and the reported fix is to hand-edit M to add ApiKeyName as the third argument of OData.Feed — so Web API is not a zero-M path. DOCUMENTED for the Web connector: "The Web API authentication type is available in Power BI Desktop and Power Query in Excel, but isn't supported in the Power BI service"; the OData page carries no equivalent note, but community reports say the Web API option is absent from the Service credential dialog for OData too. UNVERIFIED: the exact bytes on the wire for OData.Feed + Web API (one community report mentions the key appearing in the URL twice and one a Basic header; a vendor page claims "Authorization: Bearer <key>") — none confirmed by a primary source. Conclusion: the brief's "Web API" option cannot be the Service-refresh path for API keys; the realistic key transport for scheduled refresh without a gateway is Basic (any/fixed user name + key as password, see FY-001), with Web API + ApiKeyName query parameter as a Desktop/Excel-only convenience.

## Citations

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed (Power Query M reference)"
  kind: primary
  excerpt: |
    "ApiKeyName: If the target site has a notion of an API key, this parameter can be used to specify the name (not the value) of the key parameter that must be used in the URL. The actual key value is provided in the credential."

- url: https://learn.microsoft.com/en-us/powerquery-m/web-contents
  title: "Web.Contents (Power Query M reference)"
  kind: primary
  excerpt: |
    "...the key can be provided securely by specifying its name (not its value) in M, choosing Web API authentication, and entering the key value as part of the Web API credential. When used in this way, the following example will generate a request to "https://contoso.com/api/customers/get?api_key=******"."
    Usage: Web.Contents("https://contoso.com/api/customers/get", [ApiKeyName="api_key"])

- url: https://learn.microsoft.com/en-us/power-query/handling-authentication
  title: "Handling authentication for Power Query connectors"
  kind: primary
  excerpt: |
    Key field of Extension.CurrentCredential: "The API key value. Note, the key value is also available in the Password field as well. By default, the mashup engine inserts this key in an Authorization header as if this value were a basic auth password (with no username). If this type of behavior isn't what you want, you must specify the ManualCredentials = true option in the options record."

- url: https://learn.microsoft.com/en-us/power-query/connectors/web/web
  title: "Power Query Web connector"
  kind: primary
  excerpt: |
    "The Web API authentication type is available in Power BI Desktop and Power Query in Excel, but isn't supported in the Power BI service. Consider this limitation when planning to publish a semantic model or dataflow that uses this authentication type."

- url: https://learn.microsoft.com/en-us/rest/api/power-bi/gateways/update-datasource
  title: "Gateways - Update Datasource (Power BI REST API)"
  kind: primary
  excerpt: |
    The API documents credential examples for Anonymous, Basic, Key, KeyPair, OAuth 2.0, SAS Token. Key example: "credentialType": "Key", credentialData name "key". (Shows a Key credential type exists in the Service API; it is not evidence that an OData source accepts it.)

- url: https://community.fabric.microsoft.com/t5/Desktop/Does-the-quot-OData-feed-quot-connector-support-quot-Web-API/td-p/2210834
  title: "Does the "OData feed" connector support "Web API" authentication? (Fabric community)"
  kind: community
  excerpt: |
    Paraphrase of the search summary: the OData connector's Web API mode always answers "A web api key can only be specified when a web api key name is provided"; workaround is a blank query calling OData.Feed with ApiKeyName (and Implementation="2.0"); another poster says Web API "only adds a key-value pair to the URL".
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

- url: https://community.powerbi.com/t5/Service/Authentication-Method-quot-Web-API-quot-not-supported-in-Power/td-p/788208
  title: "Authentication Method "Web API" not supported in Power BI Service (Power BI community)"
  kind: community
  excerpt: |
    "Currently the authentication method "API Token" does not seem to be supported in the Power BI Service."
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

- url: https://blog.crossjoin.co.uk/2014/03/26/working-with-web-services-in-power-query/
  title: "Chris Webb: Working with Web Services in Power Query"
  kind: blog
  excerpt: |
    "the ApiKeyName option to tell Power Query the name of the query parameter that should contain the ... API token" ... "This only works if authentication takes place through a query parameter" ... "it can't be used if authentication needs to take place via a HTTP header". (2014 post; quotes as extracted by the page-fetch tool.)

- url: https://granit-fx.dev/dotnet/business/analytics/odata-power-bi/
  title: "Granit docs: OData feed — Power BI / Excel / Tableau"
  kind: blog
  excerpt: |
    Vendor page claims that with "Web API" Power BI sends the pasted key as an "Authorization: Bearer <key>" header on every request. This contradicts the Microsoft references above and is not corroborated; treat as unverified.

## Notes

- Section 4.2 of the brief assumes the key arrives as a Basic password with empty user name. That is documented for custom-connector Key auth only. For native OData.Feed the documented mechanism is ApiKeyName (query string), which needs the user to edit M, exposes the key to URL logging on the server side, and is not available in the Service.
- Server-side recommendation that survives every variant: accept the key (a) as Basic password with any or empty user name, (b) as a named query parameter (for Web API + ApiKeyName in Desktop/Excel), and never rely on a custom header (Headers in M force Anonymous credentials and put the secret in the PBIX).
- Spike must verify with a header-logging endpoint: Desktop + Web API without ApiKeyName (expect the error), Desktop + Web API with ApiKeyName="apikey" (expect ?apikey=...), whether the Service dialog offers any Key/Web API method for that published model, and Basic with empty user name (does Desktop/Service allow an empty user name).
