Unreleased
==========

OData endpoint for Power BI
---------------------------

- Read-only OData v4 endpoint under ``/odata`` (FEAT-188), disabled unless
  ``ODATA_ENABLED`` is true. Slugs opt in through ``attributes.odata``. See
  ``docs/ODATA.md`` for settings, credentials and what has been verified.
  Basic and Entra ID sign-in need an unreleased navigator-auth version.
- PostgreSQL and BigQuery push down a lower and an upper bound on one column
  as a single ``range``, for OData and qsurl queries.
- GET and POST on ``/api/v1/service/queries/{slug}`` accept a TrocToken sent on
  the request: individual stored queries of the default store, with the policies
  and row filters of its user. These requests used to answer 404. Saved
  pipelines answer 403 to a TrocToken.

Datasource and driver policies
------------------------------

- ``datasource:use`` and ``driver:use`` are now checked on the real datasource and
  driver of a stored query, also for qsurl and OData. The driver used to be checked
  as ``driver:db``. A policy that allows only ``driver:db`` starts to deny queries on
  other drivers, such as ``pg`` or ``bigquery``: review ``driver:use`` rules before upgrading.

5.4.0 (2026-12-27)
==================

Authentication and query access
-------------------------------

- **Breaking change.** QuerySource requires navigator-auth 1.0 and
  navigator-session 1.2 or newer. Coordinate the authentication database
  upgrade, configure independent ``AUTH_SECRET_KEY`` and ``AUTH_DEVICE_API_KEY``
  secrets and reissue existing API keys. See ``policies/HARDENING.md``.
- ``QS_PBAC_ENABLED`` and ``QS_PBAC_STRICT_BOOT`` now default to true.
  Deploy the policy directory before starting QuerySource.
- GET and POST on ``/api/v1/service/queries/{slug}`` accept ``X-API-KEY``
  for individual stored queries in the default store. Policies and row
  filters apply to the key owner. Query Executor and MultiQuery reject keys,
  including requests for saved pipelines.
- The literal ``service`` path takes precedence over tenant routing. Use
  ``/api/v1/queries/service/{slug}`` for a tenant named ``service``.

Query observability and compatibility
-------------------------------------

- HTTP execution logs now record an invocation and a final usage event
  through the shared navigator-auth audit log. The event includes outcome,
  duration, HTTP status and cache state. Removed raw query and parameter
  dumps from the execution logs.
- OpenTelemetry instruments report query counts and durations. See
  ``docs/env.example`` for OTLP configuration.
- Fixed browser service imports, exception handling and Selenium challenge
  button lookup.
- The deprecated ``loop=`` argument and ``h_filtering`` alias remain available
  in this release.

5.3.2 (2026-12-27)
==================

Relaxed browser driver pins
---------------------------

- ``playwright`` moves from ``==1.52.0`` to ``>=1.60.0`` and ``selenium`` from
  ``>=4.28.1`` to ``>=4.35.0``, so other packages can install newer versions.
- Run ``playwright install`` after upgrading: each version needs its own browser builds.

5.3.1 (2026-12-24)
==================

Separate PostgreSQL users per function (FEAT-187)
-------------------------------------------------

- New optional variables ``QS_DATASOURCES_*``, ``QS_MANAGEMENT_*``, ``QS_EXECUTOR_*``,
  ``QS_MULTIQUERY_*`` and ``QS_MULTIQUERY_WRITE_*`` (``_USER`` and ``_PWD``). With none
  set, nothing changes. See ``docs/DATABASE_USERS.md``.
- Setting only one value of a pair stops startup.
- Fixed: the datasource lookup sends the name as a bound parameter.

**BREAKING: queries/run only accepts read statements (FEAT-186)**
-----------------------------------------------------------------

- ``POST /api/v1/queries/run`` accepts ``SELECT``, ``WITH``, ``UNION``, ``SHOW``,
  ``DESCRIBE`` and ``EXPLAIN`` without ``ANALYZE``. Any other statement answers **403**.
- SQL that sqlglot cannot parse answers **400**.
- Non-SQL drivers are not checked.
- ``/api/v2/test/queries`` and ``/api/v3/queries`` keep accepting writes.
- Raw queries on the three endpoints are logged at DEBUG with parameter names, never values,
  but inline literals do appear.
- ``sqlglot`` is now a core dependency.

Datasource writes are restricted and credentials are hidden (FEAT-185)
----------------------------------------------------------------------

- ``PUT``, ``POST`` and ``DELETE`` datasource requests require the
  ``superuser``, ``admin`` or ``dba`` group. Missing user sessions receive
  ``401`` and other groups receive ``403``; both cases emit a ``WARNING``.
  Clients authorized only by IP, host or User-Agent must use a user session.
- Writes to ``public.datasources`` are rejected on destinations, guarded SQL,
  hooks, raw queries, stored slugs and variables, regardless of PBAC state.
  Existing pipelines or slugs that maintain this table must move to the API;
  search stored definitions for ``datasources`` to find affected slugs.
- Deployments with a custom policy directory must add the shipped
  ``dba_datasource_management`` policy so DBA users can pass PBAC checks:
  ``datasource:read`` and ``datasource:list`` on ``datasource:*``, priority 50,
  without ``enforcing``.
- Recommended database backstop for the read-only role:
  ``REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.datasources FROM <PG_USER>;``.
  The SQL check cannot see writes hidden inside existing functions or views.
- The SQL check is a text match: it can also reject a read that contains a write
  keyword, such as ``SELECT ... FROM public.datasources FOR UPDATE``.
- Datasource responses and credential-check errors redact passwords, tokens and
  DSN secrets. When posting an unchanged record, omit credentials that were
  redacted by a previous GET; otherwise the redacted placeholder may be stored.

5.3.0 (2026-12-03)
==================

**BREAKING: query stores need a schema migration**
--------------------------------------------------

- Run ``docs/sql/user_filtering.sql`` on ``public.queries`` and repeat its two
  ``ALTER TABLE`` statements for every tenant ``<schema>.queries``.
- Upgrade **every** instance that shares a store to 5.3.0 and migrate in the
  same maintenance window, without definition writes in between.
- 5.3.0 on an un-migrated store: creating or upserting definitions fails.
- 5.2.x on a migrated store: its models reject unknown columns; do not keep
  older instances running after the migration.

Per-user automatic filtering (FEAT-184)
---------------------------------------

- New definition columns ``user_filtering`` and ``user_filter_options``. Run
  ``docs/sql/user_filtering.sql`` on every query store (ADD-only).
- Enforced in the parser; denials answer **403**; invalid options answer 500.
- ``h_filtering`` is deprecated: still accepted, never consulted, reported in
  describe as an alias of ``user_filtering``. Removed in 5.4.0.

5.2.6 and earlier
=================

PBAC coverage for the management API, the direct driver route and describe (FEAT-182)
-------------------------------------------------------------------------------------

- **Behaviour change for hosts running ``QS_PBAC_ENABLED=true``.** Management
  and direct-driver calls now need explicit grants. Hosts whose policy set has
  a ``*:*`` allow floor (e.g. navigator-api's ``baseline.yaml``) keep working
  unchanged; narrower setups MUST grant the new actions before upgrading, or
  these calls start returning 404. With PBAC off nothing changes.
- New actions: ``slug:view`` (``GET /api/v1/management/queries*`` and
  ``/api/v1/management/query-stores``; the list and ``:meta`` are evaluated on
  ``slug:*``, all-or-nothing), ``slug:manage`` (``POST/PUT/PATCH/DELETE`` on
  ``/api/v1/management/queries*`` and ``POST …/{slug}/move``) and
  ``driver:query`` (the direct route ``/api/v2/queries/{driver}/{source}/{attribute}``,
  evaluated on ``driver:<driver>``). ``policies/defaults.yaml``
  ``admin_full_access`` grants all three.
- Fixed: the direct driver route returned 404 for everyone, admins included,
  once PBAC was on (it evaluated ``slug:execute`` on an empty slug name).
- Fixed: ``POST /api/v2/test/queries`` ran free SQL with no PBAC check. It now
  requires ``raw_query:execute`` and ``driver:use`` on the requested driver,
  like ``POST /api/v1/queries/run``.
- New ``QS_DESCRIBE_EXECUTE_FALLBACK`` (default ``true``): set to ``false`` to
  stop describe list/detail/columns accepting ``slug:execute`` as a fallback.
- New ``QS_PBAC_STRICT_BOOT`` (default ``false``): abort startup when
  ``QS_PBAC_ENABLED`` is on but the PBAC bootstrap fails, instead of running
  with enforcement off.

Timezone transforms hosted in QuerySource (FEAT-174)
----------------------------------------------------

- New ``drop_timezone`` transform: drops timezone information keeping each
  value's own local wall-clock; mixed UTC offsets and date-only values with an
  offset (``2025-09-15-07:00`` → local midnight) are handled.
- ``change_timezone``: new keyword-only ``column``, ``tz_column`` (per-row
  target timezone) and ``default_timezone``; naive input without ``from_tz`` is
  now localized as UTC instead of being left unconverted; nonexistent DST times
  are shifted forward instead of failing the whole column.
- New ``convert_timezone`` transform: Flowtask-compatible alias of
  ``change_timezone``.
- New public helpers ``parse_datetime_series`` and ``to_wall_clock``.

pandas 3 compatibility for datetime and fill transforms
-------------------------------------------------------

- ``convert_to_datetime`` / ``to_timestamp``: values with mixed UTC offsets
  (e.g. DST ``-07:00``/``-08:00``) no longer stay as strings under pandas>=3.
  By default they are normalized to UTC (same instant, ``datetime64[ns, UTC]``)
  and a warning is logged. Pass the new ``infer_tz=True`` parameter to keep
  each value's own offset instead (``object`` dtype, the pandas<3 result).
- ``convert_to_datetime`` / ``to_timestamp``: tz-aware results keep their
  timezone explicitly instead of relying on a swallowed ``astype`` error, and
  conversion errors are logged instead of printed.
- ``fill_nulls``: filling a string-dtype column with a non-string value
  (e.g. ``False``) no longer raises ``TypeError`` under pandas>=3.
- Datetime parsing (FEAT-171) no longer loses values silently under pandas>=3:
  already-parsed tz-aware values with mixed offsets, naive/aware mixtures and
  mixed fractional precision are all kept, and date-only values with an offset
  (``2025-09-15-07:00``) parse as midnight at that offset instead of 07:00.
- ``to_excel_date`` and ``change_timezone`` accept mixed-offset input;
  ``change_timezone`` converts tz-aware input directly and ignores ``from_tz``
  with a warning.
- ``extract`` and ``add_timestamp_to_time`` accept mixed-offset input and use
  each value's own local time (``23:30-07:00`` is day 15, not 16 as in UTC).

Describe API for query slugs (FEAT-148)
---------------------------------------

New read-only endpoints for discovering stored query slugs without executing them:
``GET /api/v1/queries/describe`` (paginated list), ``GET /api/v1/queries/{slug}/describe``
(definition + typed variables), ``GET /api/v1/queries/{slug}/columns`` (prepared, never
executed) and ``GET /api/v1/queries/vocabulary`` (relative-date keywords).

Tenant-scoped endpoints (when FEAT-147 tenant registry is enabled):
``GET /api/v1/{tenant}/queries/describe``, ``GET /api/v1/{tenant}/queries/{slug}/describe``,
and ``GET /api/v1/{tenant}/queries/{slug}/columns`` serve per-tenant definitions via the tenant
registry. Access control, redaction, and all pagination/filtering rules apply identically.

- Access rules: Requires a principal (session or sessionless authz). List visibility requires ``slug:list`` or ``slug:execute``; detail and columns require ``slug:describe`` or ``slug:execute``. Denials return ``404`` to prevent enumeration.
- Redaction: Sensitive fields (like ``query_raw``) are redacted unless the principal has ``slug:describe_raw``. Admin-only fields (like ``dwh_info``, ``cache_options``) are visible only to superusers or members of ``QS_DESCRIBE_ADMIN_GROUPS``.
- Configuration: Configured via ``QS_DESCRIBE_MAX_SCAN`` (default 10000), ``QS_DESCRIBE_ADMIN_GROUPS`` (default admin,superuser), and ``QS_DESCRIBE_COLUMNS_TIMEOUT`` (default 5).
- Policy: Default policies in ``policies/defaults.yaml`` (such as ``admin_full_access``) are updated to grant ``slug:describe`` and ``slug:describe_raw``.
- Behaviour change: Relative-date keywords (``TODAY``, ``YESTERDAY``, ``FDOM``, ``LDOM``, ``CURRENT_YEAR``, ``CURRENT_MONTH``, ``LAST_YEAR``) now resolve consistently on raw-query providers for untyped and date/datetime/timestamp conditions. Environment overrides for ``UDF_LIST``, ``PG_CONSTANTS``, and ``PG_UDF`` now accept comma-separated values.

Row-oriented outputs — DataFrame results and swallowed errors
-------------------------------------------------------------

The ``iter`` output format now honours its contract and returns a list of
dictionaries for ``pandas.DataFrame`` results (``bigquery``, ``deltatbl``,
``iceberg`` providers) instead of passing the frame through. Iterating a
DataFrame yields column names, not rows, so every writer declaring
``output_format = 'iter'`` received garbage: ``aiocsv`` raised
``AttributeError`` in ``CSVWriter``/``TSVWriter`` and the writers'
``TmpFile.__aexit__`` returned a truthy value, suppressing the exception —
``slug:csv`` answered HTTP 200 with only the header line. ``slug:txt`` and the
report writers (``slug:html``, ``slug:pdf``) were broken by the same cause.

- ``iterFormat.serialize`` converts DataFrames to records
  (``NaN``/``NaT``/``NA`` -> ``None``) via the new
  ``querysource.utils.dataframes`` helpers.
- ``CSVWriter``/``TSVWriter`` apply the same normalisation defensively, for
  callers handing a frame straight to a writer.
- ``TmpFile.__aexit__`` no longer suppresses exceptions, so writer errors
  surface as HTTP 500 instead of a silent, truncated 200.
Drop invalid ``Content-Range`` header from streamed responses
------------------------------------------------------------

``AbstractWriter.stream_response()`` advertised
``Content-Range: bytes 0-16384/<content-length>`` on ``200`` responses that
carry the **full** body. The header is only defined for ``206``/``416``
(RFC 9110 s14.4), the range is off by one (inclusive positions, so
``0-16384`` spans 16385 bytes) and for any body under 16385 bytes the
last-byte-pos exceeded the complete length, making the field value invalid.
QuerySource does not honour request ``Range`` headers at all, so nothing
relied on it. ``Content-Length`` is unchanged.

FEAT-090 — Query Slug list pagination
-------------------------------------

**BREAKING**: ``GET /api/v1/management/queries`` now returns a paginated
envelope (``{"data": [...], "meta": {...}}``) instead of a bare JSON array.
The response is capped at 200 rows per request (default page size 50).

New query parameters on ``GET /api/v1/management/queries``:

- ``page`` (int, default ``1``)
- ``page_size`` (int, default ``50``, max ``200``)
- ``sort=<field>[:asc|desc]`` — allowlisted columns only
  (``query_slug``, ``description``, ``program_slug``, ``provider``,
  ``is_cached``, ``created_at``, ``updated_at``)
- ``search=<term>`` — ``ILIKE '%term%'`` across ``query_slug``,
  ``description``, ``program_slug`` and ``source``
- ``fields=<csv>`` — same allowlist as before, now validated against
  ``QueryModel.columns`` (unknown columns rejected with ``400``)

Any remaining query-string key that matches a ``QueryModel`` column is
still accepted as an equality filter; unknown / unsafe keys are dropped
rather than forwarded to SQL.

New response headers: ``X-Total-Count``, ``X-Page``, ``X-Page-Size``,
``X-Total-Pages``. Empty results return ``204 No Content`` with
``X-Total-Count: 0`` (same semantics as the previous ``NoDataFound`` path).

Unchanged:

- ``GET /api/v1/management/queries/{slug}``
- ``GET /api/v1/management/queries:meta``
- ``GET /api/v1/management/queries/{slug}:insert``
- ``PUT`` / ``POST`` / ``PATCH`` / ``DELETE`` verbs


2.8.0 (2022-09-29)
==================

- new support for models based on datamodel
- upgraded version of asyncdb
- migrated parsers to cython
- added support for stored procedures in SQL Server driver.


2.7.7 (2022-08-02)
==================

- Removing dependency of navigator.conf
- added new navigator-session dependency
- security fixes
- bump version packages.
