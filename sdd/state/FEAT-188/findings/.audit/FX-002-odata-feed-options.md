---
id: FX-002
query_id: Q077
type: web_research
intent: "OData.Feed options: Implementation="2.0", ODataVersion, Headers, ApiKeyName, Query, Concurrent, MoreColumns, IncludeAnnotations, OmitValues, Timeout, ExcludedFromCacheKey; which require hand-written M."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-002 — OData.Feed options and which ones force the user to write M

## Summary

DOCUMENTED (M reference): `OData.Feed(serviceUri, optional headers, optional options)` accepts Query, Headers, ExcludedFromCacheKey, ApiKeyName, Timeout (default 600 s), EnableBatch (default false), MaxUriLength (default 2048; exceeding it fails unless EnableBatch), Concurrent (default taken from the service's AsynchronousRequestsSupported annotation, otherwise sequential), ODataVersion (3 or 4; otherwise decided by the OData-Version response header), FunctionOverloads (V4 default true), MoreColumns (default false), IncludeAnnotations / IncludeMetadataAnnotations (default none), OmitValues (ODataOmitValues.Nulls) and Implementation ("2.0" or null). The reference does not explain what Implementation="2.0" changes. DOCUMENTED (Microsoft Learn, Azure DevOps): the query the Power BI Desktop UI generates already ends with `[Implementation="2.0"]`, and Microsoft tells users to hand-edit it to `[Implementation="2.0",OmitValues = ODataOmitValues.Nulls,ODataVersion = 4]` because "By default, Power Query generates a separate request for every null value it encounters". The Get Data dialog only offers the URL (Basic) or URL parts (Advanced) plus the credential prompt, so EVERY option other than the UI-generated Implementation="2.0" — Headers, ApiKeyName, Query, Concurrent, MoreColumns, IncludeAnnotations, OmitValues, ODataVersion, Timeout, ExcludedFromCacheKey — requires the Advanced Editor. OBSERVED (blog, Chris Webb + Microsoft engineer comment): Implementation="2.0" arrived in the June 2018 Desktop release as a new, faster OData engine; with it top-level functions are no longer inferred from `$metadata` and must be in the service document to appear in the Navigator; the Query option rejects keys that start with `$` ("OData.Feed custom query options cannot start with '$'"), so it can carry custom options and `@alias` values but not `$filter`/`$top`. UNVERIFIED: how the Web API credential interacts with ApiKeyName on the native connector (key in URL query vs Authorization header) — covered by the auth lane; log it in the spike.

## Citations

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn)"
  kind: primary
  excerpt: |
    Query: Programmatically add query parameters to the URL without having to worry about escaping.
    Headers: Specifying this value as a record will supply additional headers to an HTTP request.
    ApiKeyName: If the target site has a notion of an API key, this parameter can be used to specify the name (not the value) of the key parameter that must be used in the URL. The actual key value is provided in the credential.
    Timeout: ... The default value is 600 seconds.

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn) — Concurrent / MaxUriLength / Implementation"
  kind: primary
  excerpt: |
    Concurrent: ... When not specified, the value will be determined by the service's AsynchronousRequestsSupported annotation. If the service does not specify whether AsynchronousRequestsSupported is supported, requests will be made sequentially.
    MaxUriLength: ... If exceeded and EnableBatch is true then the request will be made to an OData $batch endpoint, otherwise it will fail (default is 2048).
    Implementation: Specifies the implementation of the OData connector to use. Valid values are "2.0" or null.

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn) — MoreColumns / IncludeAnnotations / OmitValues / FunctionOverloads"
  kind: primary
  excerpt: |
    MoreColumns: A logical (true/false) when set to true, adds a "More Columns" column to each entity feed containing open types and polymorphic types. ... Defaults to false.
    IncludeAnnotations: A comma separated list of namespace qualified term names or patterns to include with "*" as a wildcard. By default, none of the annotations are included.
    OmitValues: Allows the OData service to avoid writing out certain values in responses. If acknowledged by the service, we will infer those values from the omitted fields.
    FunctionOverloads: ... Default value for V3: false. Default value for V4: true.

- url: https://learn.microsoft.com/en-us/powerquery-m/odataomitvalues-type
  title: "ODataOmitValues.Type - PowerQuery M (Microsoft Learn)"
  kind: primary
  excerpt: |
    ODataOmitValues.Nulls | "nulls" | Allows the OData service to omit null values.

- url: https://learn.microsoft.com/en-us/azure/devops/report/powerbi/odataquery-connect
  title: "Connect with Data by Using OData Queries - Azure DevOps (Microsoft Learn)"
  kind: primary
  excerpt: |
    By default, Power Query generates a separate request for every null value it encounters. This behavior can produce thousands of requests and cause throttling on your account.
    Scroll to the end of the query and find [Implementation="2.0"].
    Replace it with: [Implementation="2.0",OmitValues = ODataOmitValues.Nulls,ODataVersion = 4]
    OmitValues = ODataOmitValues.Nulls — Tells Analytics to skip null values, which prevents Power Query from generating extra requests that lead to throttling.

- url: https://learn.microsoft.com/en-us/power-query/connectors/odata-feed
  title: "Power Query OData Feed connector (Microsoft Learn)"
  kind: primary
  excerpt: |
    Supported capabilities: Basic; Advanced (URL parts, Open type columns); Select related tables.
    Choose the Basic button and enter a URL address in the text box. This URL should be the root of the OData service you want to connect to.

- url: https://blog.crossjoin.co.uk/2018/06/27/odata-performance-power-bi/
  title: "Chris Webb's BI Blog: OData Performance Improvements In The June 2018 Power BI Desktop Release"
  kind: blog
  excerpt: |
    It looks like all new code generated by the Power Query Editor uses the Implementation="2.0" option for OData.Feed()
    an existing Power Query query will only benefit from these changes if you make a small change to its M code.
    (comment, Curt Hagenlocher, 2018-07-02) we no longer infer top-level functions from the metadata document; they must now be present in the service document to be listed in the navigation table.

- url: https://blog.crossjoin.co.uk/2023/01/15/using-odata-feed-and-the-query-option-to-avoid-the-dynamic-data-sources-error-in-power-bi/
  title: "Chris Webb's BI Blog: Using OData.Feed and the Query option to avoid the dynamic data sources error in Power BI (2023)"
  kind: blog
  excerpt: |
    OData.Feed custom query options cannot start with '$'.
    This is a deliberate design decision on the part of the Power Query team.
    More importantly, you can use the Query option with OData parameter aliases.

## Notes

- The statement about "a separate request for every null value" is written for Azure DevOps Analytics (navigation-property/complex nulls); whether a flat, navigation-free model like ours triggers the same per-null requests is UNVERIFIED — test a slug with many NULLs and count requests with and without OmitValues.
- `OmitValues` only works "If acknowledged by the service": spec side is the `omit-values=nulls` preference (Protocol 8.2.8.6) and a Preference-Applied response header. Supporting it is optional; decide in the spike.
- `Concurrent`'s default being driven by a Capabilities annotation is the one place where Microsoft documents that OData.Feed reads a Capabilities term (see FX-004).
- MaxUriLength default 2048: long folded `$filter` lists (e.g. merges folded into `a eq 1 or a eq 2 ...`) will fail or need `$batch`; we do not plan `$batch`, so document the limit.
- An Ideas post (search snippet only, not fetched) reported Implementation="2.0" being rejected in the online service as "isn't a valid OData.Feed option"; age and current status unknown.
