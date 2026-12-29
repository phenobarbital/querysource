---
id: FX-007
query_id: Q079
type: web_research
intent: "Type mapping: Postgres/pandas types to Edm and how each lands in Power Query types (dates with/without zone, decimals, Int64, Guid, Binary, booleans, JSON, arrays, nulls)."
executed_at: 2026-12-27T23:40:00Z
parent_id: null
depth: 0
---

# FX-007 — Edm type mapping for Postgres/pandas columns and how Power Query sees them

## Summary

DOCUMENTED (OASIS): OData 4 has no zone-less timestamp type — the temporal primitives are Edm.Date ("Date without a time-zone offset"), Edm.DateTimeOffset ("Date and time with a time-zone offset"), Edm.TimeOfDay and Edm.Duration; temporal Precision defaults to 0 (whole seconds) and Decimal Scale defaults to 0, so both facets must be written explicitly; "some clients are unable to support a precision greater than 28 for decimal properties and 7 for temporal properties". In JSON, Int16/32/64, Single, Double and Decimal are JSON numbers unless the client asked for `IEEE754Compatible=true`, in which case Int64 and Decimal (and the count) MUST be strings and the response Content-Type must carry the parameter; Binary, Date, DateTimeOffset, Duration, Guid and TimeOfDay are JSON strings; null is JSON `null`; a 4.0 payload may only use exponent notation for Edm.Decimal when `ExponentialDecimals=true` was negotiated. Nullable defaults to true for single-valued properties; collection-valued properties should state Nullable explicitly. DOCUMENTED (Microsoft): Power Query has Date/Time/Timezone (`datetimezone`), which "is converted into Date/Time when loaded into the model", Duration becomes Decimal number in the model, Binary cannot be loaded into the model, Decimal number is a 64-bit float with at most 15 significant digits, Fixed decimal (Currency) keeps 4 decimals / 19 digits, Whole number is Int64; structured sources supply column types from their schema. OBSERVED (community): an Edm.DateTimeOffset property always lands as Date/Time/Timezone; a DateTimeOffset value serialized without an offset fails with "Cannot convert the literal '2024-05-01T00:00:00' to the expected type 'Edm.DateTimeOffset'"; an Edm.Decimal value in exponent form fails with "Cannot convert the literal '8.675E-06' to the expected type 'Edm.Decimal'". UNVERIFIED (no primary table exists for OData.Feed): the exact M type chosen for Edm.Date (expected `date`), Edm.TimeOfDay (`time`), Edm.Decimal (`number` vs Decimal.Type vs Currency.Type by Scale), Edm.Guid (`text`), Edm.Binary (`binary`), Collection(...) (list column) and complex types (record column), and whether OData.Feed ever sends IEEE754Compatible.

## Citations

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 3.3 Primitive Types"
  kind: primary
  excerpt: |
    Edm.Date | Date without a time-zone offset
    Edm.DateTimeOffset | Date and time with a time-zone offset, no leap seconds
    Edm.Decimal | Numeric values with decimal representation
    Edm.TimeOfDay | Clock time 00:00-23:59:59.999999999999
    Edm.Guid | 16-byte (128-bit) unique identifier

- url: https://docs.oasis-open.org/odata/odata-csdl-xml/v4.01/odata-csdl-xml-v4.01.html
  title: "OData CSDL XML Representation Version 4.01 — 7.2.3 Precision / 7.2.4 Scale / 7.2.1 Nullable"
  kind: primary
  excerpt: |
    Note: service authors SHOULD be aware that some clients are unable to support a precision greater than 28 for decimal properties and 7 for temporal properties.
    If not specified for a decimal property, the decimal property has arbitrary precision. If not specified for a temporal property, the temporal property has a precision of zero.
    If not specified, the Scale facet defaults to zero.
    If no value is specified for a single-valued property, the Nullable attribute defaults to true.

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 7.1 Primitive Value"
  kind: primary
  excerpt: |
    Null values are represented as the JSON literal null.
    Values of types Edm.Byte, Edm.SByte, Edm.Int16, Edm.Int32, Edm.Int64, Edm.Single, Edm.Double, and Edm.Decimal are represented as JSON numbers, except for -INF, INF, and NaN which are represented as strings.
    Values of type Edm.Binary, Edm.Date, Edm.DateTimeOffset, Edm.Duration, Edm.Guid, and Edm.TimeOfDay are represented as JSON strings whose content satisfies the rules binaryValue, dateValue, dateTimeOffsetValue, durationValue, guidValue, and timeOfDayValue respectively

- url: https://docs.oasis-open.org/odata/odata-json-format/v4.01/odata-json-format-v4.01.html
  title: "OData JSON Format Version 4.01 — 3.2 Controlling the Representation of Numbers"
  kind: primary
  excerpt: |
    The IEEE754Compatible=true format parameter indicates that the service MUST serialize Edm.Int64 and Edm.Decimal numbers (including the count, if requested) as strings.
    If not specified, or specified as IEEE754Compatible=false, all numbers MUST be serialized as JSON numbers.
    OData JSON request and response payloads that format Edm.Int64 and Edm.Decimal values as strings MUST specify this format parameter in the media type sent in the Content-Type header.
    For payloads with an OData-Version header equal to 4.0 the ExponentialDecimals=true format parameter indicates that the service MAY serialize Edm.Decimal numbers in [exponential notation]

- url: https://learn.microsoft.com/en-us/power-query/data-types
  title: "Data Types in Power Query (Microsoft Learn)"
  kind: primary
  excerpt: |
    Date/Time/Timezone | type datetimezone, DateTimeZone.Type | Represents a UTC Date/Time with a time-zone offset. It's converted into Date/Time when loaded into the model.
    Decimal number ... The largest precision that can be represented in a Decimal Number type is 15 digits long.
    Fixed decimal number | Currency.Type | ... The decimal separator always has four digits to its right and allows for 19 digits of significance.
    Structured data sources such as databases, Power Query reads the table schema from the data source and automatically displays the data by using the correct data type for each column.

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-data-types
  title: "Data types in Power BI Desktop (Microsoft Learn)"
  kind: primary
  excerpt: |
    When you load a column with these data types into the Power BI model, a Date/Time/Timezone column converts into a Date/time data type, and a Duration column converts into a Decimal number data type.
    The Binary data type isn't supported outside of the Power Query Editor. ... if you try to load Binary columns into the Power BI model, you might run into errors.

- url: https://community.fabric.microsoft.com/t5/Developer/Is-it-possible-to-load-a-DateTime-column-into-Power-BI-from/m-p/3924356
  title: "Is it possible to load a DateTime column into Power BI from an OData feed? (Fabric Community, 2024)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    When an OData property is typed Edm.DateTimeOffset, Power BI always parses it as "Date/Time/Zone". Formatting the value as ISO 8601 without offset ("2024-05-30T12:00:00") gives: DataSource.Error: OData: Cannot convert the literal '2024-05-01T00:00:00' to the expected type 'Edm.DateTimeOffset'. Converting after load cannot fold.

- url: https://community.fabric.microsoft.com/t5/Developer/Cannot-convert-the-literal-to-the-expected-type-Edm-Decimal/m-p/1816996
  title: "Cannot convert the literal to the expected type 'Edm.Decimal' (Fabric Community)"
  kind: community
  excerpt: |
    (search-engine snippet; the forum page returned HTTP 403 to the fetcher, so this is a close paraphrase, not a verified verbatim quote)
    A refresh failed with: Cannot convert the literal '8.675E-06' to the expected type 'Edm.Decimal' — the value arrived in scientific notation.

## Notes

Proposed mapping (spec-legal; the Power Query column is the EXPECTED landing type and must be confirmed in the spike, except where marked documented/observed):

| Postgres / pandas | Edm type and facets | JSON | Power Query (expected) |
|---|---|---|---|
| timestamptz / datetime64[ns, tz] | Edm.DateTimeOffset Precision="6" | "2026-01-31T12:00:00.123456Z" (offset or Z mandatory — observed error otherwise) | datetimezone (observed); becomes Date/Time in the model (documented) |
| timestamp (no zone) / datetime64[ns] | no native Edm type. Options: Edm.DateTimeOffset serialized as UTC "Z" (declare the convention), or split into Edm.Date + Edm.TimeOfDay | string | datetimezone, or date + time |
| date | Edm.Date | "2026-01-31" | date |
| time | Edm.TimeOfDay Precision="6" | "07:59:59.999" | time |
| interval / timedelta64 | Edm.Duration | "P1DT2H" | duration; Decimal number in the model (documented) |
| numeric(p,s) / Decimal | Edm.Decimal Precision="p" Scale="s" (cap p at 28) | plain JSON number, never exponent form (observed error); string only if IEEE754Compatible=true was requested | number / fixed decimal — verify precision loss beyond 15 digits |
| numeric (unconstrained) | Edm.Decimal Scale="variable" (or Edm.Double if approximate is acceptable) | JSON number | number |
| float8 / float4 | Edm.Double / Edm.Single | JSON number; NaN/INF as strings "NaN"/"INF"/"-INF" | number |
| bigint / int64 | Edm.Int64 | JSON number by default | Int64 |
| int / smallint | Edm.Int32 / Edm.Int16 | JSON number | Int64-compatible whole number |
| boolean | Edm.Boolean | true / false | logical |
| uuid | Edm.Guid | "01234567-89ab-cdef-0123-456789abcdef" | text |
| bytea | Edm.Binary | base64url string | binary (cannot be loaded into the model — documented); consider not exposing |
| text / varchar | Edm.String (MaxLength optional) | string | text |
| json / jsonb | Edm.String containing the JSON text (simplest, foldable as text) — or Edm.Untyped / open complex type (4.01, client support unverified) | string | text (user parses with Json.Document) |
| array (int[], text[]) | Collection(Edm.Int32) etc., Nullable stated explicitly | JSON array | list column to expand (expansion does not fold); alternative: serialize as Edm.String |
| pandas nullable / NaN / NaT | Nullable="true" (the default) | null | null |

- pandas pitfalls: `NaN` in a float column must become JSON `null` unless the column is genuinely Edm.Double with NaN semantics ("NaN" string); integer columns with nulls come back from pandas as float64 — the CSDL type must come from the slug schema, not from the dataframe dtype.
- Because the CSDL schema is static per slug while dataframes are inferred per execution, type drift between `$metadata` and payload is the main runtime risk: Power Query validates values against the declared Edm type (both observed errors above are of that kind).
- Do not send `IEEE754Compatible=true` in Content-Type unless the request Accept asked for it; the spec forbids adding format parameters the client did not specify (Protocol 8.2.1).
- Incremental refresh interacts with the choice for timestamps: RangeStart/RangeEnd are Date/Time while Edm.DateTimeOffset lands as Date/Time/Timezone (see FX-009).
