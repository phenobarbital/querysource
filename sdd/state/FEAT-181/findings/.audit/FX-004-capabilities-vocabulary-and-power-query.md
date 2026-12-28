---
id: FX-004
query_id: Q078
type: web_research
intent: "How a server declares capabilities (Org.OData.Capabilities.V1 annotations) and whether Power Query honours them."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-004 — Declaring capabilities in CSDL and what Power Query does with them

## Summary

DOCUMENTED (OASIS): capabilities are declared as CSDL annotations from the `Org.OData.Capabilities.V1` vocabulary, typically on the EntitySet (or the entity container for service-wide terms): `FilterRestrictions` (Filterable, RequiresFilter, RequiredProperties, NonFilterableProperties, FilterExpressionRestrictions), `SortRestrictions` (Sortable, AscendingOnlyProperties, NonSortableProperties), `CountRestrictions` (Countable; covers both `/$count` and `$count=true`), `TopSupported`, `SkipSupported`, `SelectSupport`, `ExpandRestrictions`, `FilterFunctions` ("If not specified, null, or empty, all functions and operators may be attempted"), `ConformanceLevel`, `AsynchronousRequestsSupported`; the 4.01 minimal conformance level says a service "SHOULD report capabilities through the Capabilities vocabulary". DOCUMENTED (Microsoft): the only capability term Microsoft documents OData.Feed as reading is `AsynchronousRequestsSupported`, which sets the default of the `Concurrent` option; there is no Microsoft documentation listing which other terms are honoured. OBSERVED (community, user testing without formal reference): Power BI respects `NonFilterableProperties` and `NonSortableProperties` — filters/sorts on those properties are applied locally after downloading all rows, while filterable properties produce `$filter=` — and ignores `RequiresFilter` and `RequiredProperties`; a 2018 report says the Implementation="2.0" parser ignored filter restrictions for fields with a space in the name. UNVERIFIED: any effect of `TopSupported`, `SkipSupported`, `CountRestrictions`, `FilterFunctions`, `SelectSupport`, `Filterable=false`/`Sortable=false` on what OData.Feed emits. Practical reading: annotations are a hint that may stop Power Query from folding on specific columns, never an enforcement mechanism — the server must still handle or reject (501) whatever arrives.

## Citations

- url: https://github.com/oasis-tcs/odata-vocabularies/blob/main/vocabularies/Org.OData.Capabilities.V1.md
  title: "OData Capabilities Vocabulary (Org.OData.Capabilities.V1), OASIS odata-vocabularies"
  kind: primary
  excerpt: |
    FilterFunctions | [String] | List of functions and operators supported in filter expressions. If not specified, null, or empty, all functions and operators may be attempted.
    FilterRestrictions | FilterRestrictionsType | Restrictions on filter expressions
    SortRestrictions | SortRestrictionsType | Restrictions on orderby expressions
    CountRestrictions | CountRestrictionsType | Restrictions on /$count path suffix and $count=true system query option
    TopSupported | Tag | Supports $top   /   SkipSupported | Tag | Supports $skip

- url: https://github.com/oasis-tcs/odata-vocabularies/blob/main/vocabularies/Org.OData.Capabilities.V1.md
  title: "OData Capabilities Vocabulary — FilterRestrictionsType / SortRestrictionsType properties"
  kind: primary
  excerpt: |
    Filterable | Boolean | $filter is supported
    RequiresFilter | Boolean | $filter is required
    NonFilterableProperties | [PropertyPath] | These structural properties cannot be used in filter expressions
    Sortable | Boolean | $orderby is supported
    NonSortableProperties | [PropertyPath] | These structural properties cannot be used in orderby expressions

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 13.2.1 OData 4.01 Minimal Conformance Level"
  kind: primary
  excerpt: |
    12. SHOULD return the Core.ODataVersions annotation
    13. SHOULD report capabilities through the Capabilities vocabulary

- url: https://learn.microsoft.com/en-us/odata/webapi/capabilities-vocabulary
  title: "Capabilities vocabulary support in webapi 6x - OData (Microsoft Learn)"
  kind: primary
  excerpt: |
    <EntitySet Name="Customers" EntityType="NS">
    <Annotation Term="Org.OData.Capabilities.V1.FilterRestrictions"><Record>
    <PropertyValue Property="Filterable" Bool="true" /> <PropertyValue Property="RequiresFilter" Bool="true" />
    <PropertyValue Property="NonFilterableProperties"><Collection><PropertyPath>Name</PropertyPath> ...

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn)"
  kind: primary
  excerpt: |
    Concurrent: ... When not specified, the value will be determined by the service's AsynchronousRequestsSupported annotation. If the service does not specify whether AsynchronousRequestsSupported is supported, requests will be made sequentially.

- url: https://www.odata.org/blog/introducing-a-capabilities-vocabulary/
  title: "OData.org: Introducing a Capabilities Vocabulary (Mike Pizzo, 2013)"
  kind: blog
  excerpt: |
    Generic consumers that want to adapt based on service capabilities require a dynamic way of determining those capabilities.
    a client should always be prepared for services to fail to support any optional capabilities.

- url: https://community.fabric.microsoft.com/t5/Power-Query/OData-filter-pass-through/td-p/155386
  title: "OData filter pass-through (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    Filters on properties annotated with NonFilterableProperties are applied in Power BI, while filterable properties produce a "$filter=" request to the source. Power BI appears to ignore other FilterRestrictions annotations, such as RequiresFilter and RequiredProperties. A later reply says Power BI respects the NonFilterableProperties and NonSortableProperties annotations, tested in the absence of any formal reference material.

- url: https://community.fabric.microsoft.com/t5/Issues/New-OData-parser-Implementation-quot-2-0-quot-ignores-the-filter/idi-p/459916
  title: "New OData parser (Implementation="2.0") ignores the filter restrictions (Fabric Community Issues, 2018; quoted in a comment on the Chris Webb post)"
  kind: community
  excerpt: |
    (quoted from the blog comment by the reporter, 2018-07-11/13) The new OData parser (Implementation="2.0") unfortunately ignores the filter restrictions given in $Metadata. — later narrowed by the reporter to fields with a space in the field name.

## Notes

- The capability annotations that matter for us map directly to the partial-pushdown design: mark columns whose filter/sort cannot be pushed to the backend as NonFilterableProperties / NonSortableProperties so Power Query (reportedly) does not even try. Caveat: per the forum report Power BI then downloads ALL rows to filter locally — on large slugs that is exactly the full scan the brief wants to prevent, so the server-side cost guard is still required.
- `RequiresFilter`/`RequiredProperties` being ignored (observed) means "this slug needs a mandatory parameter" cannot be expressed to Power Query through capabilities; see FX-008.
- Annotation syntax: `<Annotation Term="Org.OData.Capabilities.V1.X">` inside the `<EntitySet>` element, or `<Annotations Target="Namespace.Container/SetName">`; the document needs an `edmx:Reference` + `edmx:Include` for the vocabulary namespace if an alias is used.
- Spike: publish two otherwise identical entity sets, one with NonFilterableProperties/NonSortableProperties/TopSupported=false/SkipSupported=false/CountRestrictions Countable=false and FilterFunctions limited to eq, and diff the requests Desktop sends (with Implementation="2.0", the UI default).
