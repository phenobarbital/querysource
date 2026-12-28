---
id: F091
query_id: "Q084"
type: web_research
intent: "JSON response details: @odata.context URL forms (including $select), error response body format, ETags, gzip, OData 4.0 vs 4.01 differences relevant to Power Query."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FX-010]
---

# F091 — JSON payload details: context URLs, error body, ETags, compression, 4.0 vs 4.01

## Summary

DOCUMENTED (OASIS): the context URL is `{service-root}/$metadata` for the service document, `$metadata#{entity-set}` for a collection of entities, `$metadata#{entity-set}{select-list}` when only a subset of properties is returned (e.g. `$metadata#contacts(fullname)`), and `$metadata#Collection({type-name})` when the result is not bound to one entity set (e.g. a function without EntitySet); with `metadata=minimal` it "MUST be the first property of any JSON response". A collection response is `{"@odata.context": ..., "value": [...]}` plus `@odata.count` when requested and `@odata.nextLink` on partial pages. Errors: a single JSON object with one member `error` containing required non-empty `code` and `message` and optional `target`, `details[]` and `innererror`; unsupported functionality answers `501 Not Implemented` and "SHOULD include a response body describing the functionality not implemented". ETags are optional for read-only services ("A response MAY include an ETag header"; `@odata.etag` MAY be applied to an entity or collection). 4.0 vs 4.01: a 4.0 payload MUST use the `odata.` prefix (`odata.metadata=minimal`, `@odata.context`), a 4.01 payload SHOULD NOT; 4.01 adds the `in` operator, case-insensitive operator/function/query-option names, optional `$` prefix on system query options, key-less singletons, Decimal `Scale="floating"`, exponent notation for numbers, and `/$filter(...)/$count`; the response version must be the greatest supported version <= the request's OData-MaxVersion. DOCUMENTED (Microsoft): OData.Feed's `ODataVersion` option only admits 3 or 4 and the version "will be determined by the OData-Version header returned by the service"; Dataverse (a service Power Query consumes daily) answers `OData-Version: 4.0` with `@odata.context`, `@odata.etag`, `@odata.nextLink`. UNVERIFIED: how OData.Feed surfaces our error JSON to the user (it does show service text such as "Cannot convert the literal ..." in DataSource.Error messages per forum reports, but the mapping of `error.message` is unconfirmed), whether it sends `Accept-Encoding: gzip` (no source found; gzip is plain HTTP content negotiation and safe to honour when requested), whether it uses ETags/If-None-Match (no evidence), and whether it accepts 4.01 un-prefixed control information. Recommendation: answer as OData 4.0 (`OData-Version: 4.0`, prefixed annotations) while parsing 4.01 URL syntax leniently.

## Citations

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 10 Context URL (10.1, 10.2, 10.7)"
  kind: primary
  excerpt: |
    (Service document) The context URL of the service document is the metadata document URL of the service. http://host/service/ -> http://host/service/$metadata
    (Collection of entities) {context-url}#{entity-set} / {context-url}#Collection({type-name}) ... http://host/service/Customers -> http://host/service/$metadata#Customers
    (Projected) {context-url}#{entity-set}{/type-name}{select-list} ... If a result contains only a subset of properties, the parenthesized comma-separated list of the selected defined or dynamic properties ... is appended to the context URL representing the collection of entities.

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 4.5.1 context / 3.1 prefix rule"
  kind: primary
  excerpt: |
    The context control information is not returned if metadata=none is requested. Otherwise it MUST be the first property of any JSON response.
    Payloads with an OData-Version header equal to 4.0 MUST include the "odata." prefix. Payloads with an OData-Version header equal to 4.01 or greater SHOULD NOT include the "odata." prefix.

- url: https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/query/page-results
  title: "Page Results Using OData From Microsoft Dataverse Web API (Microsoft Learn) — real 4.0 payload"
  kind: primary
  excerpt: |
    HTTP/1.1 200 OK / OData-Version: 4.0 / Preference-Applied: odata.maxpagesize=2
    "@odata.context": "[Organization URI]/api/data/v9.2/$metadata#contacts(fullname)",
    "value": [ { "@odata.etag": "W/\"72201545\"", "fullname": "Yvonne McKay (sample)", "contactid": "49b0be2e-..." }, ...

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn)"
  kind: primary
  excerpt: |
    ODataVersion: A number (3 or 4) that specifies the OData protocol version to use for this OData service. When not specified, all supported versions will be requested. The service version will be determined by the OData-Version header returned by the service.

- url: https://community.fabric.microsoft.com/t5/Developer/OData-Service-Document-format-problems-with-PowerBI/td-p/1425293
  title: "OData Service Document format problems with PowerBI (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    A hand-built service document was rejected with an unsupported-format error even though the logged Accept header listed application/json;odata.metadata=minimal first; another thread shows a failure listing supported types including application/json;odata.metadata=minimal when the server returned 'text/html; charset=utf-8'.

## Notes

- Exact Content-Type to return for data and service document when the Accept asked for `application/json;odata.metadata=minimal`: echo `application/json;odata.metadata=minimal` (optionally with `;odata.streaming=true` only if requested); do not add `charset` unless requested (spec 8.2.1). aiohttp's `web.json_response` appends `charset=utf-8` by default — set the header explicitly. Whether Power Query tolerates the extra charset is unverified; avoid the question.
- `$select` and the context URL: when Power Query folds `$select=a,b` the context must become `$metadata#Set(a,b)`. Whether OData.Feed validates the select-list is unverified; emitting it correctly is cheap and matches Dataverse.
- For function imports returning rows without an EntitySet binding the context is `$metadata#Collection(Namespace.TypeName)` (see FX-008/FX-006).
- Error body: keep `message` user-readable and free of SQL/driver detail (spec security note); put a correlation id in `code` or `innererror`. Send errors with `Content-Type: application/json;odata.metadata=minimal` and `OData-Version: 4.0`. Errors raised after the 200 status has been sent (streaming a page) must leave the body malformed per spec 9.5 "In-Stream Errors" — simpler: materialize each page before sending.
- gzip: nothing in the OData spec; negotiate normally via Accept-Encoding. ETags: skip (read-only service, MAY).
- Spike checks: return a deliberate 400 and a 501 with an OData error body and record the exact text Desktop and the Service refresh history display; return `OData-Version: 4.01` with un-prefixed `@context` on a test route to learn whether 4.01 payloads are accepted.
