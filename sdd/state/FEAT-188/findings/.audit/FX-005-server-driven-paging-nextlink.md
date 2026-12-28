---
id: FX-005
query_id: Q079
type: web_research
intent: "Server-driven paging: @odata.nextLink semantics, how Power Query follows it, page sizes, Prefer: odata.maxpagesize, interplay with $top/$skip, $count=true and /$count."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-005 — Server-driven paging with @odata.nextLink

## Summary

DOCUMENTED (OASIS): a partial response MUST contain a next link and the final page MUST NOT; the client must treat the next-link URL as opaque and MUST NOT append system query options to it; the service may build it with `$skiptoken`; page size is the server's choice, optionally influenced by the `maxpagesize` (`odata.maxpagesize`) preference, which the service MAY acknowledge with `Preference-Applied`; the service MUST impose a stable ordering when `$top`/`$skip` are used without `$orderby`, and `$skip` is applied before `$top`; `$count=true` returns the total across all pages ignoring `$top`/`$skip` (as `@odata.count`, an Edm.Int64), while `/$count` returns a text/plain integer after `$filter`. Server-driven paging is the ONLY paging mechanism allowed at the minimal conformance level. DOCUMENTED (Microsoft): OData.Feed "handles it all for you automatically" — paging is driven by the `odata.nextLink` annotation in the outermost response object and stops when it is absent; "Power Query should be able to handle responses of any size, so you don't need to worry about specifying a page size preference". Microsoft's own OData services recommend server-driven paging and discourage `$top`/`$skip` client paging; Dataverse caps pages at 5,000 rows. OBSERVED (blog comment): Power Query follows `$skiptoken` next links such as `Order_Details?$select=OrderID,ProductID,Quantity&$skiptoken=11022,19`; previews add `$top=1000`. UNVERIFIED: whether the native connector sends `Prefer: odata.maxpagesize` at all (nothing found says it does), and whether it emits `$count=true` or `/$count` (Microsoft states the OData connector does not fold COUNT()). No Microsoft recommendation for a third-party page size was found; pick it from server cost (order of 1,000-10,000 rows) and validate refresh time in the spike.

## Citations

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 11.2.6.7 Server-Driven Paging"
  kind: primary
  excerpt: |
    Responses that include only a partial set of the items identified by the request URL MUST contain a link that allows retrieving the next partial set of items. ... The final partial set of items MUST NOT contain a next link.
    OData clients MUST treat the URL of the next link as opaque, and MUST NOT append system query options to the URL of a next link.
    OData services may use the reserved system query option $skiptoken when building next links. Its content is opaque, service-specific, and must only follow the rules for URL query parts.

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 8.2.8.5 Preference maxpagesize (odata.maxpagesize)"
  kind: primary
  excerpt: |
    If a collection within the result contains more than the specified maxpagesize, the collection SHOULD be a partial set of the results with a next link to the next page of results.
    ... the service MAY include a Preference-Applied response header containing the maxpagesize preference and the maximum page size applied. This value may differ from the value requested by the client.

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 11.2.6.3/11.2.6.4 $top and $skip"
  kind: primary
  excerpt: |
    If no unique ordering is imposed through an $orderby query option, the service MUST impose a stable ordering across requests that include $top.
    Where $top and $skip are used together, $skip MUST be applied before $top, regardless of the order in which they appear in the request.

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 11.2.6.5 $count and 11.2.10 /$count"
  kind: primary
  excerpt: |
    The $count system query option ignores any $top, $skip, or $expand query options, and returns the total count of results across all pages including only those results matching any specified $filter and $search.
    On success, the response body MUST contain the exact count of items matching the request after applying any $filter or $search system query options, formatted as a simple primitive integer value with media type text/plain.

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 4.5.4 count / 4.5.5 nextLink"
  kind: primary
  excerpt: |
    The nextLink control information indicates that a response is only a subset of the requested collection. It contains a URL that allows retrieving the next subset of the requested collection.
    (count) Its value is an Edm.Int64 value corresponding to the total count of members in the collection represented by the request.

- url: https://learn.microsoft.com/en-us/power-query/samples/trippin/5-paging/readme
  title: "TripPin 5 - Paging - Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    You don't need to implement your own paging logic with connectors based on OData.Feed, as it handles it all for you automatically.
    OData paging is driven by nextLink annotations contained within the response payload. The nextLink value contains the URL to the next page of data.
    To determine if there's another page of data, look for an odata.nextLink field in outermost object in the response. If there's no odata.nextLink field, all of your data is read.

- url: https://learn.microsoft.com/en-us/power-query/samples/trippin/5-paging/readme
  title: "TripPin 5 - Paging - Power Query (Microsoft Learn) — page size"
  kind: primary
  excerpt: |
    Close paraphrase (search-result rendering of the page): Power Query should be able to handle responses of any size, so you don't need to worry about specifying a page size preference—you can support whatever the service throws at you.

- url: https://learn.microsoft.com/en-us/azure/devops/report/extend-analytics/odata-query-guidelines
  title: "OData Analytics query guidelines - Azure DevOps (Microsoft Learn)"
  kind: primary
  excerpt: |
    DO use server-driven paging
    DON'T use $top and $skip query options to implement client-driven paging
    If you ask for a set that is too large to be sent in a single response, Analytics applies paging. The response includes only a partial set and a link that allows retrieving the next partial set of items.

- url: https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/query/page-results
  title: "Page Results Using OData From Microsoft Dataverse Web API (Microsoft Learn)"
  kind: primary
  excerpt: |
    If you don't specify a number, each request might return up to 5,000 table rows. ... The service ignores max page size requests larger than 5,000
    Prefer: odata.maxpagesize=2  ->  Preference-Applied: odata.maxpagesize=2
    "@odata.nextLink": "[Organization URI]/api/data/v9.2/contacts?$select=fullname&$skiptoken=..."

- url: https://learn.microsoft.com/en-us/power-query/query-diagnostics-folding
  title: "Understand Folding by using Query Diagnostics - Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    Since the ODATA connector doesn't currently support folding COUNT() to the endpoint ... we don't expect that final step to fold.

- url: https://blog.crossjoin.co.uk/2018/05/03/troubleshooting-data-refresh-performance-issues-with-odata-data-sources-in-power-bi-and-excel-using-fiddler/
  title: "Chris Webb's BI Blog: Troubleshooting Data Refresh Performance Issues With OData Data Sources ... Using Fiddler (2018)"
  kind: blog
  excerpt: |
    (reader comment, 2019-07-25, Fiddler capture) https://services.odata.org/V4/Northwind/Northwind.svc/Order_Details?$select=OrderID,ProductID,Quantity&$skiptoken=11022,19
    (author, paraphrase) the $top=1000 limit applies only to the Query Editor preview, not to Close and Apply.

## Notes

- Design implications: (1) the next link must be an absolute or root-relative URL that already contains the original `$filter`/`$select`/`$orderby` (the client may not re-append them); (2) carry an opaque `$skiptoken` (offset or keyset cursor) rather than expecting `$skip`; (3) pages must come from a deterministic order — without a stable sort key, offset paging over a re-executed query can duplicate or drop rows between pages; (4) when a request has `$top=N`, stop emitting next links once N rows have been served in total.
- The brief's "/$count a decidir": nothing found shows Power Query calling `/$count` or `$count=true`; implement `$count=true` cheaply (it is in the spec and other clients such as Excel/SSIS use it) but do not make the refresh path depend on it.
- Next links are requested with the same credential and (per spec) the same Accept; make them cacheable/stateless or tolerate retries, because each page is a separate HTTP request with its own timeout (OData.Feed Timeout default 600 s per request, see FX-002).
- Spike: measure refresh time for a 1M-row slug at page sizes 1k / 5k / 20k, check whether pages are requested sequentially (default Concurrent=false without the AsynchronousRequestsSupported annotation), and confirm that an absolute next link on a different host/scheme (behind a proxy) is not followed incorrectly.
