# OData v4 endpoint for Power BI

QuerySource can publish selected stored queries (slugs) as a read-only OData v4
service, so Power BI reads them through its OData Feed connector. The endpoint
is disabled unless `ODATA_ENABLED` is true.

Read [Support matrix](#support-matrix) before you promise anything to a user:
only part of this has been tried against Power BI, and those trials ran against
a prototype server, not this endpoint.

## What it exposes

| Route (GET only) | Returns |
|---|---|
| `/odata` and `/odata/` | Service document: the entity sets the caller may execute |
| `/odata/$metadata` | CSDL XML (`application/xml`) for the same entity sets |
| `/odata/{entity_set}` | One page of rows, with `@odata.nextLink` when more remain |
| `/odata/{entity_set}/$count` | Always `501`: counting is not supported |

Responses carry `OData-Version: 4.0`; JSON uses `odata.metadata=minimal`. There
is no write support. Only the default query store is published: tenant stores
are not reachable through `/odata`.

A slug the caller may not execute is left out of the service document and
`$metadata`, and its entity-set route answers `404`.

### Query options

Supported: `$select`, `$filter`, `$orderby`, `$top`, `$skip`, `$skiptoken`,
`$count=false` and `$format=json`. Parameters that do not start with `$` are not
query options.

`$filter` supports:

- `eq`, `ne`, `gt`, `ge`, `lt`, `le` between one property and one literal
  (`null` only with `eq` or `ne`)
- `and`, `or`, `not`, parentheses, and `in (...)`
- `contains`, `startswith`, `endswith` with a property followed by a string;
  wrapping either side in `tolower`/`toupper` makes the match case-insensitive
- literals: numbers, `true`, `false`, `null`, `'text'` (double a quote to escape
  it), dates (`2026-01-31`), date-times with an offset or `Z`
  (`2026-01-31T00:00:00Z`) and unquoted GUIDs

`$orderby` takes a comma-separated list of properties, each optionally followed
by `asc` or `desc`.

Not supported (`501`): `$expand`, `$apply`, `$search`, `$compute`, `$levels` and
any other `$` option; `$count=true` and `/$count`; a `$format` other than
`json`; arithmetic, other functions, `any`/`all`, navigation paths;
property-to-property comparisons; case conversion in a comparison; filtering or
ordering by `__rowid`.

For example:

```text
https://api.example.com/odata/Sales?$select=sale_id,amount&$filter=amount gt 100&$orderby=created_at desc&$top=100
```

### Errors

Failures use the OData envelope
`{"error": {"code": "...", "message": "...", "target": "..."}}` (`target` is
optional).

| Status | `code` | When |
|---|---|---|
| `400` | `parse` | Malformed or duplicated option, unknown property, bad literal, bad `$skiptoken` |
| `400` | `cost` | The in-memory stage would exceed `QSURL_MAX_RESIDUAL_ROWS` |
| `401` | `unauthorized` | No credential, or an invalid or expired one |
| `403` | `forbidden` | `?apikey=` in the URL, disabled key owner, API key without PBAC, per-user filter refusals, other refusals |
| `404` | `not_found` | Unknown, unpublished or unauthorized entity set |
| `405` | `method_not_allowed` | A method other than GET on an OData route; `Allow` lists the accepted ones |
| `500` | `schema` | The slug's OData declaration or column description is unusable |
| `500` | `execution` | The query failed; the cause is logged, not returned |
| `501` | `unsupported` | An option or expression outside the supported subset |
| `503` | `unavailable` | The service is temporarily unable to answer; `Retry-After` is kept when set |

Only GET is routed.

## Exposing a slug

Publishing is opt-in per slug, through the `odata` key of the slug's
`attributes` (JSON). Only the JSON boolean `true` in `enabled` publishes it.

```json
{
  "odata": {
    "enabled": true,
    "name": "Sales",
    "key": ["sale_id"],
    "partition_column": "created_at",
    "timezone": "UTC",
    "columns": [
      {"name": "sale_id", "type": "Edm.Int64", "nullable": false},
      {"name": "amount", "type": "Edm.Decimal", "precision": 18, "scale": 4},
      {"name": "created_at", "type": "Edm.DateTimeOffset", "precision": 6}
    ]
  }
}
```

A query without a single key column declares `stable_order` instead. Here the
columns come from the query itself (PostgreSQL and BigQuery only):

```json
{
  "odata": {
    "enabled": true,
    "stable_order": ["store_id", "sale_day"]
  }
}
```

| Field | Meaning |
|---|---|
| `enabled` | Must be `true` |
| `name` | Entity-set name: letters, digits and `_`, not starting with a digit. Default: the slug with other characters replaced by `_`, and a leading digit prefixed with `_` |
| `key` | Columns that identify a row. Also the tie-breaker for ordering |
| `stable_order` | Columns that order rows uniquely, for a query without a `key`. The set then gets a `__rowid` key |
| `partition_column` | A date or timestamp column; adds `<column>_date` |
| `timezone` | IANA zone, default `UTC`, used for timestamps without a zone and for `<column>_date` |
| `columns` | Declared columns. Without it the columns are read from the prepared query |

Rules:

- Declare `key` or `stable_order`. Their columns must be non-null and not
  `Edm.Binary`. In a `columns` declaration, `nullable` defaults to `true`, so
  set `"nullable": false` on every ordering column.
- Column names are the result column names: there is no renaming. With
  `columns`, only the declared columns are published.
- Declared types are `Edm.String`, `Edm.Int16`, `Edm.Int32`, `Edm.Int64`,
  `Edm.Double`, `Edm.Decimal`, `Edm.Boolean`, `Edm.Date`,
  `Edm.DateTimeOffset`, `Edm.TimeOfDay`, `Edm.Guid` and `Edm.Binary`.
- Only PostgreSQL and BigQuery can describe columns. MySQL, SQL Server and the
  other SQL providers require `columns`. An unrecognised source type becomes
  `Edm.String`.
- BigQuery integers are described as `Edm.Int64`, and array columns as
  `Edm.String` holding JSON text.
- `__rowid` is a reserved column name, and `<partition_column>_date` must not
  already exist.

Eligibility:

- The slug must be a stored query with non-empty query text, served by an SQL
  provider (ScyllaDB excluded).
- Raw SQL slugs (`is_raw`) are excluded, as are `multi`, `semantic`, `http` and
  `rest` slugs.
- The rendered query must not keep unresolved placeholders: OData sends no
  values for them.
- Two published slugs with the same entity-set name are both withheld, and a
  warning is logged.

A slug that fails these checks is missing from the service document; check the
server log for the reason.

**The publisher must verify that `key` or `stable_order` is unique.** QuerySource
does not check it. With ties, rows can repeat or go missing between pages.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `ODATA_ENABLED` | `false` | Registers the `/odata` routes |
| `ODATA_BASE_URL` | none | Public service root, e.g. `https://api.example.com/odata`; used in `@odata.context` and `@odata.nextLink` |
| `ODATA_RESOURCE_URI` | origin of `ODATA_BASE_URL` | Entra Application ID URI. Leave it unset to use the origin |
| `ODATA_AUTHORIZATION_URI` | none | Sent as `authorization_uri` in the `401` challenge |
| `ODATA_PAGE_SIZE` | `5000` | Maximum rows per page |
| `ODATA_SCHEMA_CACHE_TTL` | `900` | Seconds a resolved schema is kept; `0` disables the cache |
| `ODATA_NAMESPACE` | `QuerySource` | CSDL namespace |

With `ODATA_ENABLED=true`, startup fails unless:

- `ODATA_BASE_URL` is an HTTPS URL with a path and without user info, query or
  fragment
- `ODATA_AUTHORIZATION_URI` is an HTTPS URL (required even if you only use API
  keys)
- `ODATA_RESOURCE_URI`, when set and not empty, equals the origin of
  `ODATA_BASE_URL`
- `ODATA_PAGE_SIZE` is positive and `ODATA_SCHEMA_CACHE_TTL` is not negative

`QSURL_MAX_RESIDUAL_ROWS` (default `50000`) also applies, see
[Paging and ordering](#paging-and-ordering).

## Credentials

Every request needs a credential. A request without one gets `401` with
`WWW-Authenticate: Bearer authorization_uri="<ODATA_AUTHORIZATION_URI>"`.

The caller always acts as a Navigator user: `slug:execute`, `datasource:use`,
`driver:use` and row filters apply to that user. A Navigator session cookie or
bearer token also works; the bearer must belong to the same user as the session.

### API key

An API key acts as its owner. It needs the `navigator_auth.backends.APIKeyAuth`
backend enabled and PBAC in operation.

**Header.** This works with the released navigator-auth:

```bash
curl -H "X-API-KEY: <api-key>" "https://api.example.com/odata/"
```

**Basic password.** The key is the password of HTTP Basic; the user name is
ignored. This needs a navigator-auth release with the FEAT-144 companion
changes, **which is not released yet**. Without it, Basic sign-in does not work
on this endpoint.

```bash
curl -u "powerbi:<api-key>" "https://api.example.com/odata/"
```

In Power BI Desktop, choose *Get data > OData feed*, enter the service root
(`https://api.example.com/odata`), select *Basic*, and give the key as the
password.

**Keys in the URL are rejected.** Any `/odata` request with `?apikey=` gets
`403`.

**Replacing a key** (keys expire; the lifetime is 90 to 730 days, default 180).
Manage keys with your own session or bearer, since a key cannot manage keys:

1. Create a new key: `POST /api/v1/api_keys` with
   `{"name": "powerbi", "duration_days": 180}`. The key is returned only once.
   It has a new device id, so update any policy tied to the old one.
2. Update the data source credential in Power BI.
3. Run a refresh and confirm it succeeds.
4. Revoke the old key: `DELETE /api/v1/api_keys/{device_id}`.

navigator-auth FEAT-144 adds `POST /api/v1/api_keys/{device_id}/rotate`
(successor key plus a grace period) for the same procedure. It is not available
until that release.

### Organizational account (Microsoft Entra ID)

**Not available yet and never tried against Power BI.** It needs the unreleased
navigator-auth companion (FEAT-144), which verifies the Entra token. What
follows is the intended setup.

1. Register an application in **your own tenant only** (single tenant).
2. Set its Application ID URI to the value of `ODATA_RESOURCE_URI` (by default
   the origin, e.g. `https://api.example.com`, without `/odata`).
3. Expose the delegated scope `user_impersonation`.
4. Pre-authorise the Power BI and Power Query client IDs that Microsoft
   documents.
5. Set `ODATA_AUTHORIZATION_URI` to your tenant's authorize endpoint, e.g.
   `https://login.microsoftonline.com/<tenant-id>/oauth2/authorize`.
6. Configure token verification (audience, allowed tenant, scope, client IDs) in
   navigator-auth, as its release documents.

Account linking: the caller must already have a Navigator user with a verified
Azure identity, matched by tenant id and object id (`tid`, `oid`). The user
principal name is display information only, and no account is linked
automatically. A token without both claims, or without a linked user, gets
`401`. Accounts from a second tenant are not supported.

### Navigator OAuth through the custom connector

**The connector is not available yet.** The custom Power Query connector for
signing in against the navigator-auth OAuth2 server has been deferred
(issue:4bdf93ac4ddf). Refresh in the Power BI Service would also need an
on-premises data gateway installed in the customer's tenant. No support is
claimed for this path.

## Paging and ordering

A page holds at most `ODATA_PAGE_SIZE` rows. When more remain, the response has
an `@odata.nextLink` with a `$skiptoken`; follow it as given. `$top` limits the
total across all pages, and `$skip` applies before the first one.

A `$skiptoken` is tied to the entity set, the slug definition and the query
options. If any of them change, it is refused with `400`.

Every request is ordered: your `$orderby`, completed with `key` (or
`stable_order`) as the tie-breaker. For a set with `__rowid`, its value is the
row's zero-based position in the filtered, ordered result, so it is not a
durable identifier.

Pages are separate queries by offset. **Rows inserted, deleted or re-sorted while
a client is paging can be repeated or skipped.** Query data that does not change
during a refresh, or filter to a closed window.

**What runs in the database.** PostgreSQL, BigQuery and the generic SQL provider
receive filters, ordering and the page window when the whole filter can be
pushed down. An `or` or `not`, a second condition on one column other than a
range, or a text match shorter than 3 characters (any text match on the generic
SQL provider) is evaluated in memory, and then so is the page window. MySQL and
SQL Server never receive ordering or the window, so every page reads the whole
filtered result. A text value is
sent to the database only when it holds letters, digits, spaces and `_.:/+@-`,
does not look like a number and contains no word the query parsers treat
specially (such as `null`, `is`, `between`, `order by` or `TODAY`). Every `ne`,
`in` over dates, and filters on a column that also names a template placeholder
or a fixed condition of the slug are filtered in memory. A slug with its own
`filtering` or with `user_filtering` sends no client filter to the database. Whenever something
runs in memory, a result larger than `QSURL_MAX_RESIDUAL_ROWS` fails with `400`
`cost`. See [QSURL.md](QSURL.md#pushdown-and-residual-evaluation).
For a slug with its own outer `ORDER BY`, the requested `$orderby` and page window
run in memory so the request order wins; this path is also bounded by
`QSURL_MAX_RESIDUAL_ROWS`.

## Incremental refresh

Declare `partition_column` on a date or timestamp column. `$metadata` then also
offers `<column>_date` (`Edm.Date`).

In Power Query, create the Date/Time parameters `RangeStart` and `RangeEnd`
(case-sensitive) and filter with a half-open window, so adjacent partitions
share no rows:

```text
[created_at_date] >= Date.From(RangeStart) and [created_at_date] < Date.From(RangeEnd)
```

Power BI sends, for example:

```text
$filter=created_at_date ge 2026-01-01 and created_at_date lt 2026-01-03
```

QuerySource rewrites this to a range on `created_at`: for a date column the same
dates, for a timestamp column midnight in the slug's `timezone`. PostgreSQL and
BigQuery receive both bounds in the database query. Other providers receive one
and apply the other in memory, under the cost limit above.

`<column>_date` accepts `eq`, `gt`, `ge`, `lt`, `le` and `in`, but not `ne` or
text functions. It may be used in `$orderby` only as the last key.

The trials below sent this filter by hand; no incremental refresh policy has
been applied yet.

## Support matrix

Recorded on 2026-12-29 against the prototype server
(`scripts/odata_spike/server.py`), not against this endpoint. Power BI Desktop
version: not recorded.

| Spike | Client | Gateway | Result | Evidence |
|---|---|---|---|---|
| 1 Basic key | Desktop | n/a | pass | 12 rows loaded (two pages of 6) over public HTTPS |
| 1 Basic key | Service on-demand | without gateway (none available; with-gateway not run) | pass | refresh completed |
| 1 Basic key | Service scheduled | with gateway | not verified | |
| 1 Basic key | Service scheduled | without gateway | not verified | |
| 2 Organizational account | Desktop | n/a | not verified (not run, issue:677178966723) | needs a verified domain and Entra app registration |
| 2 Organizational account | Service scheduled | per result of row above | not verified (not run, issue:677178966723) | |
| 3 Folding on `created_at_date` | Desktop, manual query filter | n/a | pass | 6 rows for a two-day window; incremental policy not applied |
| 3 Folding on `created_at` | Desktop, manual query filter | n/a | pass | 6 rows for a two-day window; incremental policy not applied |

Also not verified: any trial against the finished `/odata` endpoint, the
`X-API-KEY` header from Power BI, and the custom connector. Microsoft documents
Basic refresh in the Service as requiring a gateway, so the gateway-free result
above is one observation, not a supported configuration.
