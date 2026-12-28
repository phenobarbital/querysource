---
id: FX-009
query_id: Q080
type: web_research
intent: "Incremental refresh over an OData source: RangeStart/RangeEnd folding requirements, date column typing, known limitations."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-009 — Incremental refresh over OData: folding and date-typing requirements

## Summary

DOCUMENTED (Microsoft): incremental refresh filters the table with two reserved, case-sensitive Date/Time parameters, `RangeStart` and `RangeEnd`; "Both the parameters data type and the filtered data column must be Date/Time data type and the format must be the same. If not, the query can't be folded"; the filter must use `>=`/`<` (equality on only one side) to avoid duplicate rows across partitions; the data source "must support query folding" for it to be effective — in a pure import policy "the query mashup engine might compensate and apply the filter locally, which requires retrieving all rows for the table from the data source", defeating the purpose, and the real-time DirectQuery partition strictly requires folding (out of scope here). "There's no requirement for final query to support folding": for web sources the parameters "can be integrated into the HTTP request" by hand, and each partition query "must be executed in a single query". DOCUMENTED (Microsoft, Business Central): a date comparison on an OData.Feed-based source folds to `$filter=postingDate gt 2022-08-17`, so date-column folding over OData is real. OBSERVED (community): OData v4 has no Edm.DateTime, so a timestamp column arrives as Edm.DateTimeOffset -> Date/Time/Timezone, which does not match the Date/Time parameters; reported workarounds are comparing against `DateTime.AddZone(RangeStart, 0)` / DateTimeZone values, or building `$filter` text into the feed URL with DateTime.ToText (which itself is not folding and can raise the dynamic-data-source refresh problem); several threads report no `$filter` reaching the server when the comparison was done in a later step or after a type-conversion step. UNVERIFIED: whether `[col] >= DateTime.AddZone(RangeStart,0) and [col] < DateTime.AddZone(RangeEnd,0)` on an Edm.DateTimeOffset column folds to `$filter=col ge ...Z and col lt ...Z` with the native connector today, and whether the incremental-refresh dialog accepts it without the "unable to confirm folding" warning — this is a mandatory spike item. A 2020 forum statement that OData was "not officially supported" for incremental refresh could not be confirmed against current documentation, which lists requirements rather than a connector allow-list.

## Citations

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/incremental-refresh-overview
  title: "Configure incremental refresh and real-time data for Power BI semantic models - overview (Microsoft Learn)"
  kind: primary
  excerpt: |
    Table data is filtered by using Power Query date/time parameters with the reserved, case-sensitive names RangeStart and RangeEnd.
    The RangeStart and RangeEnd parameters, which must be the date/time data type, filter table data based on the date column.
    For web-based data sources, the RangeStart and RangeEnd parameters can be integrated into the HTTP request.

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/incremental-refresh-overview
  title: "Incremental refresh overview (Microsoft Learn) — query folding section"
  kind: primary
  excerpt: |
    If the filter is specified in a query step after the initial source query, it's important that query folding combines the initial query step with the steps that reference the RangeStart and RangeEnd parameters.
    There's no requirement for final query to support folding.
    If it's a pure Import mode policy without real-time data, the query mashup engine might compensate and apply the filter locally, which requires retrieving all rows for the table from the data source. This can cause incremental refresh to be slow, and the process can run out of resources ... effectively defeating the purpose of incremental refresh.

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/incremental-refresh-troubleshoot
  title: "Troubleshoot incremental refresh and real-time data (Microsoft Learn)"
  kind: primary
  excerpt: |
    Both the parameters data type and the filtered data column must be Date/Time data type and the format must be the same. If not, the query can't be folded.
    In most cases, a warning is shown in the Incremental refresh policy dialog indicating if the query to be executed against the data source doesn't support query folding.
    A query with filters based on RangeStart and RangeEnd must be executed in a single query.

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/incremental-refresh-configure
  title: "Configure incremental refresh for Power BI semantic models (Microsoft Learn)"
  kind: primary
  excerpt: |
    In the Name field, enter RangeStart (case-sensitive). In the Type field, select Date/Time from the dropdown.
    Important: Verify queries have an equal to (=) on either RangeStart or RangeEnd, but not both. If the equal to (=) exists on both parameters, a row could satisfy the conditions for two partitions, which could lead to duplicate data in the model.
    ... you can create a function that converts the date/time value in the parameters to match the integer surrogate key of the data source table without losing foldability.

- url: https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/webservices/web-service-pbi-performance
  title: "Power BI Dataset Load Performance - Business Central (Microsoft Learn)"
  kind: primary
  excerpt: |
    filteredRows = Table.SelectRows(salesInvoices_table, each [postingDate] > Date.From(Date.AddMonths(LastRefreshDate, -12)))
    For a LastRefreshDate of 2022-08-17, the Power BI connector adds this $filter predicate to the API call: /v2.0/PRODUCTION/api/v2.0/salesInvoices?$filter=postingDate gt 2022-08-17&company=CRONUS USA, Inc.

- url: https://learn.microsoft.com/en-us/power-query/data-types
  title: "Data Types in Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    Date/Time/Timezone | type datetimezone, DateTimeZone.Type | Represents a UTC Date/Time with a time-zone offset. It's converted into Date/Time when loaded into the model.

- url: https://community.fabric.microsoft.com/t5/Power-Query/Incremental-Refresh-with-Odata/m-p/2086202
  title: "Incremental Refresh with Odata (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    "Query folding is not a hard requirement for incremental refresh. The DateTime field however is." The thread suggests converting RangeStart and RangeEnd to DateTimeZone values when the OData service expects that type; a poster notes OData v4 date-time objects are DateTimeOffset and that no $filter dates appeared in the requests on the server side. Another reply: both RangeStart and RangeEnd need to be included as filters in the OData feed URL, not in subsequent steps.

- url: https://community.fabric.microsoft.com/t5/Power-Query/OData-Incremental-refresh-compatible-with-schedule-refresh/m-p/3113646
  title: "OData Incremental refresh compatible with schedule refresh (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    Building the $filter string with DateTime.ToText (format yyyy-MM-ddTHH:mm:ssZ) worked but "DateTime.ToText break query folding"; another user reports a dummy filter step on RangeStart/RangeEnd let incremental refresh and scheduled refresh both work.

- url: https://www.sqlgene.com/2019/10/01/query-folding-workaround-for-azure-devops-and-power-bi/
  title: "SQLGene: Query folding workaround for Azure Devops and Power BI (2019)"
  kind: blog
  excerpt: |
    none of my filters where getting pushed down to the source ... As a workaround, I was able to put my filters in the URL.
    ...&$filter=ChangedDate%20gt%202018-12-30T23:59:59.99Z

## Notes

- Contradiction: Microsoft's troubleshooting page says the source "must support query folding" and that the column must be Date/Time; the overview says the final query need not fold and that web sources may splice the parameters into the request; a forum answer says folding is "not a hard requirement". Reconciled reading: the policy can be DEFINED without folding, but each partition refresh then downloads everything, so for our purposes server-side folding of the range filter is the real requirement.
- Typing options for the partition column, to test in the spike (publish a slug with all three and compare the folded URLs):
  A. Edm.DateTimeOffset column + `DateTime.AddZone(RangeStart, 0)` in the filter step (one extra hand-edited expression; folding unverified);
  B. an additional Edm.Date column (e.g. `event_date`) filtered with `Date.From(RangeStart)` — the Business Central doc shows this comparison shape folding to `gt 2022-08-17`; day granularity only, fine for daily partitions but note Date.From(RangeEnd) with `<` is still correct for whole-day partitions;
  C. an Edm.Int32/Int64 surrogate `yyyymmdd` column with the documented DateKey function pattern (documented as foldable for SQL; unverified for OData).
- The server must accept both literal shapes in `$filter`: `2022-08-17` (Edm.Date) and `2018-12-30T23:59:59.99Z` / with numeric offset (Edm.DateTimeOffset), and comparisons `ge`/`gt`/`lt`/`le` combined with `and`.
- Service-side specifics: incremental refresh runs many partition queries per refresh (one per period), all against the same base URL — keep the data-source URL equal to the service root so scheduled refresh needs neither a gateway nor "Skip Test Connection" (FX-001/FX-008), and make sure per-credential rate limits tolerate the burst.
- "Query folding is NOT applied when loading data preview" (Business Central doc) — do not judge folding from the editor preview requests; check the requests issued by Apply/refresh.
