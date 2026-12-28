---
id: FX-001
query_id: Q077
type: web_research
intent: "OData.Feed minimum server surface: service document, $metadata (CSDL XML), JSON format, OData-Version headers, requests sent on connect and navigation, OData minimal conformance level."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-001 — Minimum server surface OData.Feed needs

## Summary

DOCUMENTED (OASIS): the OData 4.0 Minimal Conformance Level requires a service document at the service root, JSON-format responses, server-driven paging (next links, no other mechanism) for partial results, the OData-Version response header, correct handling of Accept and OData-MaxVersion, and either correct evaluation or `501 Not Implemented` for unsupported query functionality; `$metadata` (CSDL XML) and `$expand` are only SHOULD, and `$select`/`$filter`/`$top` first become MUST at the Intermediate level. DOCUMENTED (Microsoft): OData.Feed nevertheless calls `/$metadata` automatically "to determine schema and type information about the response", so for Power Query CSDL XML is in practice mandatory; it builds the Navigator from the service root, and it determines the protocol version from the OData-Version header the service returns. DOCUMENTED (spec): the service document is a JSON object with `@odata.context` = the metadata URL (no fragment) and a `value` array of `{name, kind, url}` entries; `$metadata` must be returned as XML (`application/xml`) when no format preference is given; a 4.0 payload MUST use the `odata.`-prefixed forms (`application/json;odata.metadata=minimal`, `@odata.context`, `@odata.nextLink`), and `metadata=minimal` must still carry context, count (if requested) and nextLink. OBSERVED (community/blog): on connect Power Query hits the service root (several times) and `$metadata`; previews request the entity set with `$top=1000`, the load requests it without `$top`; a captured Desktop Accept header starts with `application/json;odata.metadata=minimal;q=1.0` followed by lower-priority fallbacks including `application/xml`; a wrong `$metadata` content type (e.g. text/html from a redirect) fails with "metadata document appears to be invalid". UNVERIFIED: the exact header set of the native connector today (whether it sends OData-MaxVersion 4.0 or 4.01, Prefer, Accept-Encoding) and whether it accepts an `OData-Version: 4.01` response — capture in the spike and answer with `OData-Version: 4.0` until proven otherwise.

## Citations

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 13.1.1 OData 4.0 Minimal Conformance Level"
  kind: primary
  excerpt: |
    1. MUST publish a service document at the service root (section 11.1.1)
    2. MUST return data according to the [OData-JSON] format
    3. MUST use server-driven paging when returning partial results (section 11.2.6.7) and not use any other mechanism
    4. MUST return the appropriate OData-Version header (section 8.1.5)
    7. MUST successfully parse the request according to [OData-ABNF] for any supported system query options and either follow the specification or return 501 Not Implemented for any unsupported functionality

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 13.1.1 items 12-13 and 13.1.2 Intermediate level"
  kind: primary
  excerpt: |
    12. SHOULD support $expand (section 11.2.5.2)
    13. SHOULD publish metadata at $metadata according to [OData-CSDLXML] and MAY publish metadata according to [OData-CSDLJSON]
    (Intermediate) 3. MUST support $select ... 5. MUST support $top ... 7. MUST support $filter
    7.1. MUST support eq, ne filter operations on properties of entities in the requested entity set

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 8.1.5 Header OData-Version / 8.2.7 OData-MaxVersion / 11.1.2 Metadata Document Request"
  kind: primary
  excerpt: |
    OData services MUST include the OData-Version header on a response to specify the version of the protocol used to generate the response payload.
    If specified, the service MUST generate a response with the greatest supported OData-Version less than or equal to the specified OData-MaxVersion.
    If a request for metadata does not specify a format preference (via Accept header or $format) then the XML representation MUST be returned.

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 5 Service Document"
  kind: primary
  excerpt: |
    A service document in JSON is represented as a single JSON object with at least the context control information and a property value.
    The value of the context control information MUST be the URL of the metadata document, without any fragment part.
    Each element MUST be a JSON object with at least two name/value pairs, one with name name ... and one with name url
    JSON objects representing a function import MUST contain the kind name/value pair with a value of FunctionImport.

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 3.1 / 3.1.1 metadata=minimal"
  kind: primary
  excerpt: |
    Note that in OData 4.0 the metadata format parameter was prefixed with "odata.". Payloads with an OData-Version header equal to 4.0 MUST include the "odata." prefix.
    If the client includes the OData-MaxVersion header in a request and does not specify the metadata format parameter ... the service MUST return at least the minimal control information.
    (minimal MUST contain) context ... etag ... count ... if requested ... nextLink: the next link of a collection with partial results

- url: https://learn.microsoft.com/en-us/power-query/samples/trippin/2-rest/readme
  title: "TripPin 2 - REST - Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    In Fiddler, there are three requests to the server:
    /Me: The actual URL you're requesting.
    /$metadata: A call automatically made by the OData.Feed function to determine schema and type information about the response.
    /Me/BestFriend: One of the fields that was (eagerly) pulled when you listed the /Me singleton.

- url: https://learn.microsoft.com/en-us/power-query/samples/trippin/2-rest/readme
  title: "TripPin 2 - REST - Power Query (Microsoft Learn) — standard OData headers"
  kind: primary
  excerpt: |
    DefaultRequestHeaders = [
    #"Accept" = "application/json;odata.metadata=minimal",  // column name and values only
    #"OData-MaxVersion" = "4.0"                             // we only support v4
    ];

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn)"
  kind: primary
  excerpt: |
    ODataVersion: A number (3 or 4) that specifies the OData protocol version to use for this OData service. When not specified, all supported versions will be requested. The service version will be determined by the OData-Version header returned by the service.

- url: https://learn.microsoft.com/en-us/power-query/connectors/odata-feed
  title: "Power Query OData Feed connector (Microsoft Learn)"
  kind: primary
  excerpt: |
    This URL should be the root of the OData service you want to connect to.
    When you enter credentials for an OData service into Power BI service ... Power BI service tests the credentials but ignores any query options that were specified in the M query.
    In cases where you're passing in a URL to the OData connector that's not just the service root ... you should select Skip Test Connection.

- url: https://blog.crossjoin.co.uk/2018/05/03/troubleshooting-data-refresh-performance-issues-with-odata-data-sources-in-power-bi-and-excel-using-fiddler/
  title: "Chris Webb's BI Blog: Troubleshooting Data Refresh Performance Issues With OData Data Sources ... Using Fiddler (2018)"
  kind: blog
  excerpt: |
    Close paraphrase: Fiddler shows several calls to the service root URL, then the entity set as .../GovernmentOrganisation?$top=1000 for the Query Editor preview; the $top limit applies only to the preview, not to Close and Apply.

- url: https://community.fabric.microsoft.com/t5/Developer/OData-Service-Document-format-problems-with-PowerBI/td-p/1425293
  title: "OData Service Document format problems with PowerBI (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    A user who logged Power BI's outgoing requests saw an Accept header that begins with application/json;odata.metadata=minimal;q=1.0, followed by other JSON, Atom, XML and plain-text types with lower q-values; the service document was still rejected with an unsupported-format error.

- url: https://community.fabric.microsoft.com/t5/Issues/Power-BI-Desktop-Odata-Feed-connection-issue-after-refreshing/idi-p/4311732
  title: "Power BI Desktop Odata Feed connection issue after refreshing (Fabric Community, Issues)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    nginx redirected to the HTTPS endpoint but Power BI did not handle it because the 308 response is labelled as HTML (application/xml vs text/html mismatch) -> "OData: The feed's metadata document appears to be invalid". A related case: the service document returned an HTTP link to the metadata document behind a load balancer/WAF.

- url: https://community.fabric.microsoft.com/t5/Power-Query/DataFormat-Error-when-refreshing-data-from-Azure-Storage-Table/m-p/4747861
  title: "DataFormat Error when refreshing data from Azure Storage Table (Fabric Community, 2025)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    A 2025 thread reports that the Power BI Service started enforcing stricter Accept headers on OData requests while Desktop still worked (case concerns Azure Table Storage).

## Notes

- Contradiction to keep in mind: the spec makes `$metadata` a SHOULD at the minimal level, but Microsoft documents that OData.Feed always requests it; treat CSDL XML as mandatory.
- The only header list from a primary Microsoft source (TripPin 2) is what a *custom* connector is told to send to imitate OData; it is not a capture of the native connector. The Accept capture comes from a forum snippet only.
- Spike must log, for Desktop AND Service (they are different hosts/client IDs): full request headers of the service-root, `$metadata` and first entity-set calls; whether a HEAD/GET on the root is used for Test Connection; behaviour when the server answers `OData-Version: 4.01` and un-prefixed `@context`.
- Serve `$metadata` with `Content-Type: application/xml`, never redirect (http->https or trailing-slash 30x) on root or `$metadata`, and keep entity-set URLs in the service document relative to the root.
- Spec section 8.2.1: "Services MUST reject formats that specify unknown or unsupported format parameters" — but be lenient with the q-valued fallback list Power Query sends; pick the first supported media type instead of failing.
