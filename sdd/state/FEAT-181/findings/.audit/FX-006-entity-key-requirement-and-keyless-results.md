---
id: FX-006
query_id: Q079
type: web_research
intent: "Is a Key mandatory on every EntityType for Power Query; behaviour with keyless entity types; workarounds."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-006 — Key requirement per EntityType and options for slugs without a natural key

## Summary

DOCUMENTED (OASIS CSDL): a Key is mandatory for any entity type used as the type of an entity set — "the entity type MUST either specify a key or inherit its key from its base type"; the key must consist of at least one non-nullable primitive property typed as Boolean, Byte, Date, DateTimeOffset, Decimal, Duration, Guid, Int16/32/64, SByte, String or TimeOfDay (not Double/Single/Binary). Only in 4.01 may entity types used for singletons or single-valued navigation properties omit the key. Complex types have no key but cannot be the type of an entity set; a function's return type "MAY be any type in scope, or a collection of any type in scope", so a keyless result is only legal as `Collection(ComplexType)` returned by a function (or as a collection-valued property). OBSERVED (community): Power Query uses the declared key for record navigation — reports include "The key matched more than one row in the table" when key values were not unique, and (search snippets whose thread URLs were not pinned, so not cited below) "the OData service omitted an expected 'Id' property from the response data" and failures when `$select` excludes key properties together with `$expand`; one thread reports Power BI failing to connect when an EntitySet is declared with `IncludeInServiceDocument="false"`. UNVERIFIED: no source was found describing what OData.Feed does with an entity set whose type has no Key (hard metadata error vs tolerated), nor how the Navigator presents a function import returning `Collection(ComplexType)`. Recommended route pending the spike: keep slugs as entity sets and always emit a synthetic, unique, non-null key (e.g. a deterministic row id as Edm.Int64 or Edm.String) when the slug declares no natural key.

## Citations

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 6.5 Key"
  kind: primary
  excerpt: |
    In order to be specified as the type of an entity set or a collection-valued containment navigation property, the entity type MUST either specify a key or inherit its key from its base type.
    In OData 4.01 responses entity types used for singletons or single-valued navigation properties do not require a key. In OData 4.0 responses entity types used for singletons or single-valued navigation properties MUST have a key defined.
    The key MUST consist of at least one property.
    Key properties MUST NOT be nullable and MUST be typed with an enumeration type, one of the following primitive types, or a type definition based on one of these primitive types

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 13.2 Entity Set"
  kind: primary
  excerpt: |
    An entity set MUST specify a type that MUST be an entity type in scope.
    An entity set MUST contain only instances of its specified entity type or its subtypes. The entity type MAY be abstract but MUST have a key defined.
    Entity sets that cannot be queried without specifying additional query options SHOULD NOT be included in the service document.

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 12.8 Return Type"
  kind: primary
  excerpt: |
    The return type of an action or function overload MAY be any type in scope, or a collection of any type in scope.

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 11.2.6.3 $top (stable ordering)"
  kind: primary
  excerpt: |
    If no unique ordering is imposed through an $orderby query option, the service MUST impose a stable ordering across requests that include $top.

- url: https://community.fabric.microsoft.com/t5/Developer/OData-Feed-Key-matched-more-than-one-row/m-p/3183024
  title: "OData Feed: Key matched more than one row (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    Accessing a record column failed with "The key matched more than one row in the table"; changing the key column's data type in a query step made the error go away.

- url: https://community.fabric.microsoft.com/t5/Desktop/Error-with-Odata-feed-if-EntitySet-declares/td-p/29691
  title: "Error with Odata feed if EntitySet declares IncludeInServiceDocument="false" (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    With IncludeInServiceDocument set to "false" on an EntitySet returned by bound functions, Power BI displays an error and fails to connect to the OData service; with "true" it works. No resolution posted.

## Notes

- No contradiction between sources; the gap is the absence of any evidence about keyless entity sets in Power Query. Because the CSDL spec forbids them outright and OData.Feed parses `$metadata` with Microsoft's OData library (a 2018 report names the assembly Microsoft.OData.Core in the 2.0 implementation — blog comment, see FX-002), assume a keyless EntitySet type is rejected until the spike proves otherwise.
- Synthetic key requirements derived from the spec and the forum reports: unique within the whole result (not per page), non-null, of a key-eligible Edm type, present in every response row even when `$select` omits it (or at least tolerated when omitted — test), and reproducible for the same row across pages of one read. It does not need to be addressable: we can answer `EntitySet(key)` with 501/404 as long as the Navigator never issues it (verify; with no navigation properties declared it should not).
- A hash of all column values is NOT unique for slugs that return duplicate rows; a positional ordinal is unique but only stable if the underlying query order is deterministic (ties to FX-005 stable-order requirement). Declaring the key column `Edm.Int64` + ordinal, or `Edm.String` + "<page-independent ordinal>", are both spec-legal.
- Hide the synthetic key from analysts? There is no CSDL "hidden" facet; users would remove the column in Power Query (which folds to `$select` without the key — make sure that works).
- Alternatives and why they are weaker: (a) function import returning Collection(ComplexType) — legal for keyless rows but, with Implementation="2.0", functions must be in the service document and `$filter`/`$select` composition on function results is unverified (see FX-008); (b) singleton — single entity, not a table; (c) collection-valued complex property on a singleton — would need expansion in Power Query and loses folding.
