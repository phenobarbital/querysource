---
id: FX-003
query_id: Q078
type: web_research
intent: "Query folding: which $filter/$select/$orderby/$top/$skip/$count operators and functions Power Query emits; behaviour when the server rejects one; how to see the folded URL."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-003 — Query folding over OData: what Power Query emits, failure behaviour, how to observe it

## Summary

DOCUMENTED (Microsoft): OData.Feed "automatically provides query folding capabilities"; the Business Central docs state that OData.Feed turns Table.RemoveColumns/Table.SelectColumns into `$select`, Table.SelectRows into `$filter` and Table.ExpandTableColumn into `$expand`, with a date comparison folding to `$filter=postingDate gt 2022-08-17`; the Query Diagnostics article shows a real folded request `Customers?$filter=ContactTitle eq 'Sales Representative'&$select=CustomerID%2CCountry` and states "the ODATA connector doesn't currently support folding COUNT() to the endpoint" (group-by/aggregation runs locally, so `$apply` and `/$count` are not emitted); the TripPin tutorial lists `$top`, `$skip`, `$count`, `$select`, `$orderby` as the built-in OData folding it replicates (Table.FirstN -> `$top`, Table.Skip -> `$skip`). OBSERVED (blogs): previews send `$top=1000`; a merge against a small list folded to `$filter=FirstName eq 'Scott' or FirstName eq 'Angel' or FirstName eq 'Ursula'&$select=...` (an `or` chain of `eq`, not the 4.01 `in` operator); adding an index column before the filter stops `$filter` from being sent. UNVERIFIED (no primary or captured evidence found): the exact text-function mapping (Text.StartsWith/Contains/EndsWith -> `startswith`/`contains`/`endswith`), `tolower`/`toupper`, date-part functions (`year`, `month`, ...), null comparisons (`eq null`), `not`, and whether `in` is ever emitted — must be captured in the spike. On rejection: Microsoft documents that OData folding can be decided at runtime ("Might fold ... likely only appear with ODBC or OData connections") and that in import mode "transforms that can't fold are instead run locally"; a blog trace of the pre-2.0 engine shows it tried to fold, got an error and then issued several slower unfolded requests, but forum reports also show hard `400` DataSource errors, so local fallback after a 400/501 is NOT guaranteed and is unverified for Implementation="2.0". To see the folded URL: Query Diagnostics "Data Source Query" column (Desktop), Fiddler, or the server access log; "View Native Query" is not a reliable signal for OData.

## Citations

- url: https://learn.microsoft.com/en-us/power-query/samples/trippin/10-tableview1/readme
  title: "TripPin 10 - Basic Query Folding - Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    As stated previously, the OData.Feed function automatically provides query folding capabilities.
    Replicate OData query folding handlers for: $top, $skip, $count, $select, $orderby
    The OnTake handler receives a count parameter ... In OData terms, you can translate this to the $top query parameter.
    The manual way to validate folding behavior is to watch the URL requests your unit tests make using a tool like Fiddler.

- url: https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/webservices/web-service-pbi-performance
  title: "Power BI Dataset Load Performance - Business Central (Microsoft Learn)"
  kind: primary
  excerpt: |
    The Business Central connector uses the OData.Feed library behind the scenes, which translates numerous the Power BI constructs into OData query parameters. For example:
    Table.RemoveColumns or Table.SelectColumns becomes $select
    Table.SelectRows becomes $filter
    Table.ExpandTableColumn becomes $expand
    ... the Power BI connector adds this $filter predicate to the API call: /v2.0/PRODUCTION/api/v2.0/salesInvoices?$filter=postingDate gt 2022-08-17&company=CRONUS USA, Inc.

- url: https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/webservices/web-service-pbi-performance
  title: "Power BI Dataset Load Performance - Business Central (Microsoft Learn) — when folding is not applied"
  kind: primary
  excerpt: |
    Query folding is NOT applied when loading data preview (such as while you are editing your query and data updates in the query editor screen).
    Be careful if you do joins with other data in Power Query. If you do, some OData.Feed limitations might apply, and the OData parameters will be applied client side instead.

- url: https://learn.microsoft.com/en-us/power-query/query-diagnostics-folding
  title: "Understand Folding by using Query Diagnostics - Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    Since the ODATA connector doesn't currently support folding COUNT() to the endpoint, and since this endpoint is limited in its operations as well, we don't expect that final step to fold.
    GET https://services.odata.org/V4/Northwind/Northwind.svc/Customers?$filter=ContactTitle eq 'Sales Representative'&$select=CustomerID%2CCountry HTTP/1.1
    Country is needed for the grouping operation, which must be performed locally because it's not performed by the ODATA endpoint.

- url: https://learn.microsoft.com/en-us/power-query/query-diagnostics
  title: "Query diagnostics - Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    In import mode, transforms that can't fold are instead run locally.
    The Data Source Query column shows the query or HTTP request and response that Power Query sends to the back-end data source.
    This column might also help determine if the Power Query evaluation was fully folded.

- url: https://learn.microsoft.com/en-us/power-query/step-folding-indicators
  title: "Query Folding Indicators in Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    The query folding indicators feature is available only for Power Query Online.
    (Might fold) They indicate either that folding or not folding is determined at runtime, when pulling results from the query, and that the query plan is dynamic. These indicators likely only appear with ODBC or OData connections.

- url: https://blog.crossjoin.co.uk/2023/01/08/odata-feed-and-the-dynamic-data-sources-error-in-power-bi/
  title: "Chris Webb's BI Blog: OData.Feed And The Dynamic Data Sources Error In Power BI (2023)"
  kind: blog
  excerpt: |
    One key differences between OData sources and other web services is that query folding is possible on OData sources.
    (URL from Query Diagnostics) .../People?$filter=FirstName eq 'Scott' or FirstName eq 'Angel' or FirstName eq 'Ursula'&$select=UserName%2CFirstName%2CLastName
    you'll need to make sure the data privacy settings ... allow query folding to take place

- url: https://blog.crossjoin.co.uk/2018/05/03/troubleshooting-data-refresh-performance-issues-with-odata-data-sources-in-power-bi-and-excel-using-fiddler/
  title: "Chris Webb's BI Blog: Troubleshooting Data Refresh Performance Issues With OData Data Sources ... Using Fiddler (2018)"
  kind: blog
  excerpt: |
    .../odata/GovernmentOrganisation?$filter=GroupName%20eq%20'Cabinet%20Office'&$top=1000
    (after Table.AddIndexColumn before the filter) only the $top filter is being applied in the call to the API, not the $filter on GroupName.

- url: https://blog.crossjoin.co.uk/2018/06/27/odata-performance-power-bi/
  title: "Chris Webb's BI Blog: OData Performance Improvements In The June 2018 Power BI Desktop Release"
  kind: blog
  excerpt: |
    Close paraphrase of the author's Fiddler comparison: the old engine tried to fold the filter, received an error from the service, then made multiple slow requests; with Implementation="2.0" "it does not try to fold the filter, but it at least does the expansion in a single request."

- url: https://community.fabric.microsoft.com/t5/Power-Query/Power-Query-breaks-my-Odata-Query/m-p/3876071
  title: "Power Query breaks my Odata Query (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    Power Query reformulated the whole OData request (including the $select column name) when a later step forced execution, and the service answered 400 Bad Request, surfaced to the user as an error.

- url: https://community.fabric.microsoft.com/t5/Power-Query/OData-server-side-support/m-p/2951043
  title: "OData server side support (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    A user observes that Filter and OrderBy operations seem to work some of the time server-side with a fallback to client-side if initially unsuccessful.

- url: https://community.fabric.microsoft.com/t5/Power-Query/View-Native-Query-always-disabled/m-p/1305544
  title: "View Native Query always disabled (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    On an OData source the option reports "Native queries aren't supported by this value"; replies recommend Query Diagnostics or watching the web traffic instead, since a greyed-out View Native Query does not prove that nothing folds.

- url: https://www.sqlgene.com/2019/10/01/query-folding-workaround-for-azure-devops-and-power-bi/
  title: "SQLGene: Query folding workaround for Azure Devops and Power BI (2019)"
  kind: blog
  excerpt: |
    (Northwind) query folding was working ... (Azure DevOps OData) none of my filters where getting pushed down to the source
    As a workaround, I was able to put my filters in the URL.
    ...WorkItems?$select=WorkItemId,WorkItemType,Title,State,ChangedDate&$filter=ChangedDate%20gt%202018-12-30T23:59:59.99Z

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part2-url-conventions.html
  title: "OData Version 4.01. Part 2: URL Conventions — 5.1.1.1 Logical Operators / In / 5.1.1.4 Canonical Functions"
  kind: primary
  excerpt: |
    4.01 Services MUST support case-insensitive operator names. Clients that want to work with 4.0 services MUST use lower case operator names.
    The in operator returns true if the left operand is a member of the right operand. The right operand MUST be either a comma-separated list of primitive values, enclosed in parentheses, or a single expression that resolves to a collection.
    Note: ISNULL or COALESCE operators are not defined. Instead, OData defines a null literal that can be used in comparisons.

## Notes

- Contradiction: staged fallback after a server error (blog trace of the legacy engine, one forum observation) versus hard 400 errors reaching the user (forum). Design consequence: the server should NOT rely on rejecting expressions to trigger local fallback. Prefer to accept every syntactically valid expression in the supported grammar and apply the non-pushable residue in the dataframe layer; reserve 501 (spec 9.3.1) for genuinely unsupported functions and verify in the spike what Desktop and Service do with it.
- Spec side of "reject": Minimal conformance item 7 requires 501 Not Implemented (not 400) for unsupported functionality of a supported query option; 400 is for malformed requests.
- `in` is an OData 4.01 SHOULD ("SHOULD support the in operator"); the only captured multi-value fold is an `or`-chain of `eq`. Support both in the parser; do not expect `in` from Power Query.
- Folding is bounded by MaxUriLength (default 2048, see FX-002) and by privacy levels (Formula Firewall can prevent folding merges).
- Spike capture list (each as an applied step, then read the URL in server logs): text filters begins with / contains / ends with / does not contain; equals with null and "is not null"; date filters (is after, between, in the previous N days, year/month filters) on Edm.Date and Edm.DateTimeOffset columns; number comparisons on Edm.Decimal/Int64; boolean; multi-select filter list (5 and 500 values); Table.Sort (-> `$orderby`?), Keep top rows, Remove top rows (-> `$skip`?), Count rows, Group By, Remove duplicates, case-insensitive compare (Comparer.OrdinalIgnoreCase -> `tolower`?). Record the literal formats used for dates, datetimeoffsets, decimals and guids.
