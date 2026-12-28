---
id: FX-008
query_id: Q079
type: web_research
intent: "Saved queries with mandatory parameters: entity sets vs function imports / unbound functions; how the Power BI navigator shows functions and the user experience."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-008 — Slugs with mandatory parameters: entity sets vs function imports

## Summary

DOCUMENTED (OASIS): a function import exposes an unbound function at the service root and is invoked with GET and inline parameters (`/Name(p1=v1,p2=@alias)?@alias=...`); it may return any type or collection, optionally tied to an entity set via the EntitySet attribute; but a function import is only listed in the service document when `IncludeInServiceDocument="true"`, and the CSDL text only allows that attribute for parameterless functions ("A function import for a parameterless function MAY indicate whether it is included in the service document. If not explicitly indicated, it is not included"). The spec also says "Entity sets that cannot be queried without specifying additional query options SHOULD NOT be included in the service document". DOCUMENTED (Microsoft): OData.Feed has a `FunctionOverloads` option controlling how "function import overloads will be listed in the navigator" (V4 default: separate entries), so functions can appear in the Navigator. OBSERVED (blog + Microsoft engineer comment, 2018): with Implementation="2.0" — which the UI generates by default — "we no longer infer top-level functions from the metadata document; they must now be present in the service document to be listed in the navigation table"; users saw functions disappear from the Navigator after the upgrade. OBSERVED (community/blog): where a function is listed, it shows as an "fx" entry, prompts for the parameter values and is referenced in M as `Source{[Name="City",Signature="function (Year as number) as table"]}[Data]`; calling an unbound function by hand works with `OData.Feed(".../GetNearestAirport(lat = @latitude, lon = @longitude)", null, [Implementation="2.0", Query=[#"@latitude"="100", #"@longitude"="0"]])` and needs "Skip Test Connection" in the Service. UNVERIFIED: whether Power Query folds `$filter`/`$select`/`$top` onto a function-import result, and whether Desktop lists a parameterised function import that a server puts in the service document against the letter of the spec. Net: function imports are the semantically correct model for mandatory parameters but give a worse and less predictable Power BI experience than entity sets; an entity set whose mandatory inputs have server-side defaults (or are expressed as filterable columns) keeps the no-M Navigator flow.

## Citations

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 13.6 Function Import"
  kind: primary
  excerpt: |
    A function import MUST specify the name of an unbound function in scope. All unbound overloads of an imported function can be invoked from the entity container.
    If the imported function returns an entity or a collection of entities, a simple identifier or target path value MAY be specified to identify the entity set that contains the returned entities.
    A function import for a parameterless function MAY indicate whether it is included in the service document. If not explicitly indicated, it is not included.

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 13.2 Entity Set"
  kind: primary
  excerpt: |
    An entity set MAY indicate whether it is included in the service document. If not explicitly indicated, it is included.
    Entity sets that cannot be queried without specifying additional query options SHOULD NOT be included in the service document.

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — 11.5.4.1 Invoking a Function"
  kind: primary
  excerpt: |
    To invoke a function through a function import the client issues a GET request to a URL identifying the function import and passing parameter values using inline parameter syntax. The canonical URL for a function import is the service root, followed by the name of the function import.
    Services MAY support omitting the parentheses when invoking a function import with no parameters, but for maximum interoperability MUST also support invoking the function import with empty parentheses.

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 5 Service Document"
  kind: primary
  excerpt: |
    The value of the value property MUST be a JSON array containing one element for each entity set and function import with an explicit or default value of true for the attribute IncludeInServiceDocument and each singleton exposed by the service
    JSON objects representing a function import MUST contain the kind name/value pair with a value of FunctionImport.

- url: https://learn.microsoft.com/en-us/powerquery-m/odata-feed
  title: "OData.Feed - PowerQuery M (Microsoft Learn)"
  kind: primary
  excerpt: |
    FunctionOverloads: A logical (true/false) when set to true, function import overloads will be listed in the navigator as separate entries, when set to false, function import overloads will be listed as one union function in the navigator. Default value for V3: false. Default value for V4: true.

- url: https://blog.crossjoin.co.uk/2018/06/27/odata-performance-power-bi/
  title: "Chris Webb's BI Blog: OData Performance Improvements In The June 2018 Power BI Desktop Release (comments)"
  kind: blog
  excerpt: |
    (Curt Hagenlocher, 2018-07-02) we no longer infer top-level functions from the metadata document; they must now be present in the service document to be listed in the navigation table.
    (quoting Mike Pizzo) the service document should fully represent the information that is needed to navigate the results
    (reader reports, 2018-06/07, paraphrase) functions disappeared from the navigation list with Implementation="2.0"; removing the option restored them.

- url: https://blog.crossjoin.co.uk/2023/01/15/using-odata-feed-and-the-query-option-to-avoid-the-dynamic-data-sources-error-in-power-bi/
  title: "Chris Webb's BI Blog: Using OData.Feed and the Query option to avoid the dynamic data sources error in Power BI (2023)"
  kind: blog
  excerpt: |
    OData.Feed("https://services.odata.org/TripPinRESTierService/GetNearestAirport(lat = @latitude, lon = @longitude)", null, [Implementation = "2.0", Query = [#"@latitude" = "100", #"@longitude" = "0"]])
    you need to check the Skip Test Connection box in the credentials dialog

- url: https://community.fabric.microsoft.com/t5/Power-Query/Power-BI-Odata-feed-parameters/m-p/2182664
  title: "Power BI Odata.feed parameters (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    A user with an OData function labelled "fx" reports that clicking it prompts for a parameter and then returns a filtered table; the generated M references it as Source{[Name="City",Signature="function (Year as number) as table"]}[Data].

- url: https://learn.microsoft.com/en-us/power-query/connectors/odata-feed
  title: "Power Query OData Feed connector (Microsoft Learn)"
  kind: primary
  excerpt: |
    In cases where you're passing in a URL to the OData connector that's not just the service root (for example, if you have a filter on the URL), when you set up refresh in the service you should select Skip Test Connection.

## Notes

- Tension between sources: the 4.01 CSDL wording restricts IncludeInServiceDocument to parameterless function imports, while Power Query 2.0 needs functions in the service document to list them, and a forum user does see a parameterised "fx" entry (unknown service, unknown Implementation). So the Navigator experience for parameterised function imports depends on a spec-bending service document — verify in the spike before committing.
- Options for slugs with mandatory parameters, in order of Power BI friendliness:
  1. Entity set with server-side defaults for the parameters (the slug's conditions), parameters additionally exposed as filterable columns so that `$filter=param eq value` (which Power Query does fold) is translated back into the slug's parameter binding. No M needed; full Navigator support; folding works.
  2. Entity set that answers 400/empty without the required filter + `RequiresFilter`/`RequiredProperties` annotations — reportedly ignored by Power BI (FX-004) and the preview would fail; violates "SHOULD NOT be included in the service document". Not recommended.
  3. Function import (parameterised) returning Collection(EntityType) with EntitySet="..." — correct OData; in Power BI either an "fx" entry with a parameter dialog (if listed) or hand-written M with the URL/Query-alias pattern; "Skip Test Connection" needed in the Service because the data-source URL is not the service root; folding of further steps unverified.
  4. Custom query options (non-`$` names, e.g. `?region=EMEA`) on an entity-set URL: expressible through the documented Query option without the "`$`" restriction, but requires M and Skip Test Connection.
- Spike: publish one slug both ways (entity set with defaults + function import listed in the service document) and record: what the Navigator shows, the generated M, whether a subsequent filter step produces `Func(p=1)?$filter=...`, and whether scheduled refresh in the Service works without Skip Test Connection.
