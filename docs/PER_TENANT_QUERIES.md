# Per-tenant queries

QuerySource supports multiple tenant-owned query definition stores, each with its own
schema containing a `queries` table. This enables isolated query management for different
clients or departments while sharing a single database infrastructure.

## Storage ownership and runtime program

### Physical identity

Each tenant store is identified by its canonical physical identity:

```
(database namespace, schema, table)
```

- **database namespace**: The PostgreSQL database name from the main connection
- **schema**: The tenant's schema (e.g., `client_a`, `sales_dept`)
- **table**: Always `queries` for definition storage

### Persistence versus runtime shape

Tenant-persisted definitions use the same base table structure as legacy `public.queries`
with one key difference:

| Field | Legacy store | Tenant store |
|-------|--------------|--------------|
| `program_slug` | Persisted | **Not persisted** — derived at runtime from owner schema |
| `program_id` | Optional | Required, defaults to 1 |

FEAT-176: the shape is a single flag, `QueryStore.has_program_slug`, computed at
discovery as `"program_slug" in columns` (there is no legacy/tenant contract enum).
A store **with** the column keeps and uses the stored value (any schema, not only
`public`); a store **without** it derives `program_slug=store.schema` at runtime.
The runtime adapter is never exported as DDL, schema metadata, or CRUD payloads.
The default store is the configured `QS_QUERIES_SCHEMA`.`QS_QUERIES_TABLE`.

### Provisional DDL gate

Tenant stores must be created with the following columns:

```sql
CREATE TABLE "{schema}".queries (
    query_slug VARCHAR PRIMARY KEY,
    attributes JSONB,
    cache_options JSONB,
    provider VARCHAR,
    is_cached BOOLEAN DEFAULT false,
    query_raw TEXT,
    description VARCHAR,
    columns_definition TEXT[] DEFAULT '{}'::text[],
    program_id INTEGER DEFAULT 1,
    scheduler_run_as_user_id INTEGER,
    updated_at TIMESTAMPTZ DEFAULT now()
);
```

### Legacy store migration (FEAT-151)

Deploy the code first, then run on the legacy store:

```sql
ALTER TABLE public.queries ADD COLUMN IF NOT EXISTS columns_definition TEXT[] DEFAULT '{}'::text[];
```

Reads on a store without the column return an empty list. Writes omit an empty
`columns_definition`, so un-migrated stores keep accepting writes; a non-empty value
requires the column.

### Scheduler run-as user and audit trail (FEAT-159)

**Deploy order: code first, then the DDL.** A store that has not been migrated keeps
working: `schedulable()` falls back to `NULL` for the run-as user, and schedule changes
skip the audit write with a warning. A migrated store running old code breaks every
read, so never run this DDL before the code is deployed.

Apply to `public` and to every tenant schema (`{table}` is the store's queries table):

```sql
ALTER TABLE "{schema}"."{table}" ADD COLUMN IF NOT EXISTS scheduler_run_as_user_id INTEGER;

CREATE TABLE IF NOT EXISTS "{schema}"."{table}_run_as_audit" (
    audit_id     BIGSERIAL PRIMARY KEY,
    query_slug   VARCHAR     NOT NULL,
    old_user_id  INTEGER,
    new_user_id  INTEGER,
    operation    VARCHAR     NOT NULL CHECK (operation IN ('set', 'change', 'clear')),
    changed_by   INTEGER     NOT NULL,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_info JSONB
);

CREATE OR REPLACE FUNCTION "{schema}".qs_run_as_audit_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'run-as audit is append-only'; END $$;

CREATE TRIGGER qs_run_as_audit_no_mutation
    BEFORE UPDATE OR DELETE ON "{schema}"."{table}_run_as_audit"
    FOR EACH ROW EXECUTE FUNCTION "{schema}".qs_run_as_audit_immutable();

-- Roles. Create once per cluster; run the DDL above AS qs_owner, or re-own it:
--   CREATE ROLE qs_owner NOLOGIN;
--   CREATE ROLE qs_app   NOLOGIN;
--   GRANT qs_app TO <DBUSER login>;   -- the querysource login (DBUSER = PG_USER)
ALTER TABLE    "{schema}"."{table}_run_as_audit"      OWNER TO qs_owner;
ALTER FUNCTION "{schema}".qs_run_as_audit_immutable() OWNER TO qs_owner;
REVOKE ALL ON "{schema}"."{table}_run_as_audit" FROM PUBLIC, qs_app;
GRANT  INSERT, SELECT ON "{schema}"."{table}_run_as_audit" TO qs_app;
GRANT  USAGE ON SEQUENCE "{schema}"."{table}_run_as_audit_audit_id_seq" TO qs_app;

-- Rollout check: the app login must NOT own the audit table. An owner ignores
-- REVOKE and can DISABLE TRIGGER, which would defeat append-only.
SELECT tableowner FROM pg_tables WHERE schemaname = '{schema}' AND tablename = '{table}_run_as_audit';
```

**Semantics.** `scheduler_run_as_user_id` is set, changed or cleared only when
`attributes.scheduler` is created, changed or removed through the management API
(`QueryManager`), and each change writes exactly one row to the audit table in the same
transaction. It is never accepted in a PATCH or upsert payload (rejected with
`invalid_tenant`), never changed by non-schedule edits, and never changed by the
scheduler re-sync (`POST /api/v1/qs/scheduler/jobs`).

**Grants required**:
- SELECT for read operations
- INSERT, UPDATE, DELETE for write operations
- USAGE on the schema

**Foreign keys, sequences, and triggers**: These are permitted but not required.
Copied defaults and foreign keys can still reference public objects — this is
explicitly allowed. The `program_id` column is a provisional gate; future versions
may enforce stricter validation.

## Python and HTTP API

### Python interface

```python
from querysource.services import QuerySource
from querysource.queries import QS, MultiQS

# Initialize with tenant allowlist (None = all discovered stores)
qs = QuerySource(tenant_allowlist=["client_a", "client_b"])

# Execute with explicit tenant (all of QS()/MultiQS().query() are coroutines
# — always await them from inside an async function).
result, error = await QS(slug="my_report", tenant="client_a").query()

# Execute with explicit public (bypasses allowlist for legacy store)
result, error = await QS(slug="my_report", tenant="public").query()

# Execute with no tenant (uses configured default: public.queries)
result, error = await QS(slug="my_report").query()

# Child definitions inherit parent tenant
multi = MultiQS(slug="dashboard", tenant="client_a")
await multi.query()
# Children automatically use client_a unless explicitly overridden with an
# explicit ``tenant`` key (or ``tenant: null`` for the legacy store) on
# that individual child entry — see the Query component catalog.
```

### HTTP API routes

`TenantQueryHandler` (`querysource/handlers/tenant.py`) registers execution
and inspection routes only — it never mutates a stored definition. Defining
(creating/patching/deleting) a stored query is always a **management** route
(`QueryManager`, `querysource/handlers/manager.py`), never the tenant path
below.

| Route | Handler method | Contract |
|-------|-----------------|----------|
| `GET /api/v1/{tenant}/queries/` (and without the trailing slash) | `list` | Tenant definitions listing (paginated) |
| `POST /api/v1/{tenant}/queries/` (and without the trailing slash) | `query` | Inline multi-query execution (no stored slug in the body) |
| `GET /api/v1/{tenant}/queries/{slug}` | `query` | Stored single/multi execution |
| `POST /api/v1/{tenant}/queries/{slug}` | `query` | Execute stored query with a body (conditions) |
| `HEAD /api/v1/{tenant}/queries/{slug}` | `columns` (`get_columns`) | Column inspection headers only |
| `PATCH /api/v1/{tenant}/queries/{slug}` | `columns` | Column inspection body (**not** a definition update — see note above) |
| `GET /api/v1/{tenant}/queries/{slug}/test` and `POST .../test` | `test_slug` | Dry-run: validate without executing the underlying data query |
| `GET /api/v1/management/queries/{slug}?tenant={tenant}` | `QueryManager.get` | Management read for the selected owner |
| `POST /api/v1/management/queries/{slug}` with `{"tenant": "..."}` in the body | `QueryManager.post` | Create/upsert a definition for the selected owner |
| `PATCH /api/v1/management/queries/{slug}` with `{"tenant": "..."}` in the body | `QueryManager.patch` | Update mutable fields of the selected owner's definition |
| `DELETE /api/v1/management/queries/{slug}?tenant={tenant}` | `QueryManager.delete` | Delete the selected owner's definition |

### Kind-aware dispatch on the stored-slug routes (FEAT-151)

`GET|POST /api/v1/{tenant}/queries/{slug}`, `HEAD|PATCH .../{slug}`, and
`GET|POST .../{slug}/test` all read the stored definition **once**
(`TenantQueryHandler._prepare`) and classify it as **multi iff
`runtime.provider == 'multi'`** — the same predicate the scheduler uses.
`query_raw` is never sniffed. Multi definitions execute through
`QueryHandler`/`MultiQS`; every other provider keeps exact v2 parity through
`QueryService`/`QS` (headers, Redis cache, 204/404 mapping,
`_download`/`_filename`, `queryformat`, `X-Slug`).

Authorization (`_enforce_owned_slug`, action `slug:execute`) runs **before**
the definition is loaded, for both kinds — an unauthorized caller cannot
distinguish an existing slug from a missing one; both answer 404.

**Limitation**: a `provider='multi'` row whose `query_raw` is not multi JSON
still dispatches to `QueryHandler`, which falls back to single-query mode
(v3 and scheduler parity). Conversely, a JSON multi payload saved under
`provider='db'` is treated as an ordinary single query — `provider` is the
only discriminator, by design.

#### Multi columns (`HEAD`/`PATCH`)

For a multi definition, column inspection answers from the declared
`columns_definition` array (never `attributes.columns`, which is a
single-query-only fallback):

- `HEAD`: `204` with `X-Columns`/`X-Slug` headers, plus
  `X-Message: No Columns found` when the array is empty.
- `PATCH`: `200` with the JSON list when non-empty, else `204` with
  `X-Message: No Columns available`.

Without a stored definition on the request (legacy `/api/v3` callers), the
existing `204 No Columns available` response is unchanged.

#### Multi dry-run (`GET|POST .../{slug}/test`)

Validates a stored multi definition — resolving every saved child's owner
and existence — without executing any datasource query or `EXPLAIN`. The
JSON envelope extends the single dry-run shape with `kind`, `children`,
`files`, `sources`, and `warnings`:

```json
{
  "slug": "<slug>", "kind": "multi", "works": true, "error": null,
  "generated": 0.012, "execution": null,
  "tenant": "<url tenant or null>", "store": "<schema>.<table>",
  "children": [
    {"alias": "a", "slug": "child_a", "kind": "slug", "tenant": "<resolved>", "store": "<schema>.<table>",
     "exists": true, "allowed": true, "error": null},
    {"alias": "r", "slug": null, "kind": "raw", "tenant": null, "store": null,
     "exists": null, "allowed": null, "error": null}
  ],
  "files": ["f1"], "sources": ["sharepoint"], "warnings": [],
  "conditions": {}, "query": {"queries": {"...": "..."}}
}
```

A slug child whose store could not be read has `"exists": null` and
`"error": "tenant_store_unavailable"`: its existence is unknown, and `works` is
`false`. A raw child also has `"exists": null`, but no `error`.

`conditions` / `query` are omitted when `ignore_query` is set, mirroring the
single envelope. The single envelope itself (`/queries/{slug}/test` for a
non-multi definition) is unchanged — it never gains a `kind` key.

### Selector matrix

| Input | Resolution |
|-------|------------|
| No tenant / `None` | The registry's discovered default store: the `public`-schema store if one was discovered, else the first discovered store, else the hardcoded `public.queries` fallback (`TenantRegistry.resolve`) — **not** `QS_QUERIES_SCHEMA`/`QS_QUERIES_TABLE`, which only govern the separate legacy `QueryModel`-based path used when the tenant feature is not configured at all |
| Explicit nonempty tenant | Exact registered schema, fixed table `queries` |
| Explicit `public` | Literal `public.queries`, independently from the discovered default |
| Child definition without `tenant` | Inherit parent's resolved store |
| Child definition with `tenant: null` | Explicit configured legacy store |

### Route exclusions

- `management` schema is excluded from explicit tenant registration
- Test routes (`/test`, `/qs`) preserve legacy precedence
- Slug output suffixes (`:meta`, `:insert`) are reserved

### Explicit-public override examples

```python
# Force use of legacy public store, bypassing tenant allowlist
result, error = await QS(slug="legacy_report", tenant="public").query()

# HTTP equivalent
# GET /api/v1/public/queries/legacy_report
```

### Programmatic callers and PBAC

Library callers that run a slug on behalf of a user pass `principal=QSPrincipal(...)`;
`tenant=` still selects the store. See [PBAC_PROGRAMMATIC.md](PBAC_PROGRAMMATIC.md).

### Moving a definition between stores (FEAT-176)

`GET /api/v1/management/query-stores` lists the registered stores without any
host or DSN: `{"version": 1, "data": [{"tenant", "schema", "table",
"has_program_slug", "is_default"}]}` (default first, `tenant: null`).

`POST /api/v1/management/queries/{slug}/move` with body
`{"tenant": str|null, "destination_tenant": str|null}` (both keys required,
`null` = default store, no other keys) moves one definition synchronously. It uses
the same management boundary as the CRUD writes (authenticated actor required,
`datasource:use` on `pg_admin` for a scheduled write-capable multi). Procedure:

1. Resolve both stores (`move_same_store` 400, `tenant_not_available` 404).
2. Refuse while a scheduled run of this definition is executing in this worker
   (`move_run_in_flight` 409) — pausing stops future dispatches, not a live run.
3. If this process runs the scheduler, pause the slug's origin jobs.
4. One transaction: `SELECT ... FOR UPDATE` the origin row (`query_not_found` 404),
   refuse a pipeline whose saved children would be silently re-pointed (below),
   check the destination has none (`move_target_exists` 409), record the run-as
   transfer (below), project the row onto the destination's live columns,
   `INSERT`, read the persisted row back and compare it field by field, then
   `DELETE` exactly one origin row. The readback catches a destination that
   stored something other than what was sent (a coercing column type, a
   rewriting trigger) while the origin row is still there to roll back to:
   `move_validation_failed` 400 with `details.columns`.
   `program_slug` is dropped when the destination lacks it; a destination that has
   it receives the origin's runtime value (its schema). Any other non-null,
   non-empty origin value without a destination column fails with
   `move_validation_failed` 400 and `details.columns`. `updated_by`/`updated_at`
   are stamped with the mover; `created_*` is preserved verbatim.
5. On failure before commit the paused jobs are resumed and the error returned.
6. After commit: `register_slug(slug, tenant=destination)` and remove the origin
   jobs. A re-registration failure keeps the move committed and answers 200 with
   `scheduler.status: "failed"` (`"not_configured"` without a scheduler).

**Inherited child references.** A saved child inside a multi pipeline that omits
`tenant` resolves against its parent's owner, so moving the parent re-points it —
silently, because nothing fails at move time. The pipeline then breaks on its next
run, or quietly runs a *different* definition that happens to share the slug in the
destination. The move refuses with `move_inherited_references` 409 and
`details.blockers: [{code, message, path}]` naming each `queries.<alias>.tenant` to
pin first (an explicit `null` selects the default store and is a valid pin). A
reference whose slug or tenant is templated or computed cannot be proven safe and
refuses with `move_dependency_analysis_unsupported` 409. `query_raw` is never
rewritten and SQL text is never scanned with a regex.

**Run-as transfer.** When the definition carries `scheduler_run_as_user_id`, the
move writes a `clear` event on the origin's `{table}_run_as_audit` and a `set`
event on the destination's, both attributed to the user performing the move — a
delegated execution identity never changes owner store without a trail. The
original stored identity is preserved: a move never rebinds execution to whoever
pressed Move. If either audit table is missing, the move refuses with
`move_validation_failed` 400 and `details.run_as_audit` before anything is written.

Errors use `{error_code, message, details?}`; the exact request/response contract
is `tests/fixtures/query_move_contract_v2.json`, replayed against the real handler.

**Per-worker caveat.** Each gunicorn worker has its own in-memory scheduler and
there is no cross-worker resync (no polling, no LISTEN/NOTIFY). Steps 2 and 5 only
affect the worker that served the request. Other workers keep their origin job,
but every scheduled job first runs a cheap `SELECT 1` against its own store and,
when the row is gone, skips the run and removes itself from that worker. Other
workers start the destination schedule only after a restart (or the operator's
usual reload). The cheapest safe procedure for scheduled definitions remains:
pause/stop the scheduler, move, restart.

## Discovery and allowlist

### Startup discovery

On QuerySource initialization:

1. Open metadata connection to the main PostgreSQL database
2. Query `information_schema.tables` and `information_schema.columns` for tables
   named `queries` with a `query_slug` column
3. Exclude the system schemas `information_schema`, `pg_catalog`, `pg_toast`, `pg_temp`
4. Exclude the reserved `management` schema (reserved for legacy routes)
5. Exclude any schema whose name contains a `/`
6. Register every remaining table (plus the configured `QS_QUERIES_SCHEMA`.`QS_QUERIES_TABLE`)
   and record `has_program_slug`; a table with `program_slug` is no longer rejected
7. Publish immutable registry snapshot

### Allowlist behavior

```python
# Register all discovered compatible stores
qs = QuerySource(tenant_allowlist=None)

# Register only specific stores
qs = QuerySource(tenant_allowlist=["client_a", "client_b"])

# Register none (legacy only)
qs = QuerySource(tenant_allowlist=[])
```

- `None`: All compatible discovered stores
- `[]`: None (legacy only)
- `["a", "b"]`: Only exact names

Duplicate names collapse. Tenant strings are **not** trimmed, lowercased, or
Unicode-normalized.

### Diagnostics

The registry includes diagnostics for:
- Incompatible stores (missing columns, wrong types)
- Explicitly requested but missing/invisible stores
- Explicitly requested but disallowed stores

### Restart requirements

The registry is **immutable**. To change the allowlist or refresh discovery:
restart the QuerySource instance (a fresh process — `QuerySource` uses a
Singleton metaclass, and calling `QuerySource(tenant_allowlist=...)` again
within the same process with a *different* allowlist than the one already
initialized raises an "Incompatible QuerySource reinitialization" error
rather than silently reconfiguring; calling it again with the identical
allowlist is a no-op and returns the existing instance).

## Deployment, verification and rollback

### Staged allowlist rollout

1. **Phase 1**: Deploy tenant DDL to new schema(s)
2. **Phase 2**: Initialize QuerySource with `tenant_allowlist=None` to discover
3. **Phase 3**: Test with specific tenants via HTTP/Python
4. **Phase 4**: Expand allowlist incrementally
5. **Phase 5**: Remove legacy access if desired

### DDL/program_id gate

The `program_id` column is a provisional gate reserved for future routing or
policy decisions; `TenantQueryDefinition`/`QueryModel` both default it to
`1`. Discovery's own compatibility check (`TenantRegistry._is_compatible_store`)
only strictly requires a `query_slug` column — `program_id` is **not**
currently validated or required for a store to be discovered as tenant-
compatible, so an existing tenant table created without it is still
accepted as-is (no diagnostic entry is raised for its absence).

### Cache transition

- **Cold start applies to LEGACY/public queries too, not only tenant
  ones.** The new `qs:r2:<sha256(...)>` result-cache key format
  (`querysource/cache_identity.py` `result_cache_key`) replaces the
  PREVIOUS cache key entirely for every slug-based query — before this
  feature, the result cache key was the raw provider checksum; every
  slug-based `QS.query()` call, tenant or legacy, now composes its cache
  key from `(database_namespace, schema, table, slug, definition_revision,
  provider_checksum)` instead. This means rolling out this feature cold-
  starts the ENTIRE result cache for the whole QuerySource instance — every
  previously-cached `public.queries` result becomes unreachable under the
  old key on deploy, not just new tenant-store data. Operators should
  expect a cache-miss spike immediately after rollout and size downstream
  capacity accordingly; this is a one-time transition cost, not an ongoing
  behavior change (subsequent lookups populate the new key format normally,
  and Redis eviction/TTL reclaims the old, now-orphaned keys over time).
- **No dual-read**: Old unqualified keys are not read for tenants
- **Revision hashing**: Each lookup uses stable hash of persisted fields
- **TTL preservation**: Existing TTL and refresh options remain intact

### Scheduler ownership

The scheduler uses qualified job IDs:

| Store | Job ID format |
|-------|---------------|
| Legacy (public) | `query_<slug>`, `multi_<slug>`, `cache_<slug>` |
| Tenant | `qsj2-<kind>-<store_digest>-<encoded_slug>` |

Every job carries canonical schema/table/has_program_slug and tenant selection.
Scheduler sync failures are reported in response header `X-QS-Scheduler-Sync: failed`.

**Process ownership (per-process visibility only).** `QSScheduler`'s
APScheduler instance uses an in-memory `MemoryJobStore` — jobs live only in
the process that registered them. Under gunicorn (or any multi-worker
deployment) each worker process runs its own independent scheduler and
independently discovers/registers the same rows from the DB at its own
startup, so:

- The `GET`/`POST`/`DELETE`/`PATCH` job-management HTTP routes
  (`querysource/handlers/scheduler.py`) only see and mutate **the worker
  process that served that particular request** — a `POST` to sync a slug
  against worker A never affects worker B's copy of that same job, and a
  `GET /jobs` listing reflects only one worker's view, not a
  cluster-wide one.
- Actual scheduled execution therefore fires independently, once per
  worker process, for every job every worker has registered — there is no
  cross-process coordination or distributed lock. This is unchanged,
  pre-existing `QSScheduler` behavior (not introduced by per-tenant
  queries) but applies identically to every qualified tenant job.
- Operators running more than one worker process should account for this
  when sizing schedules (e.g. a `cache_refresh_job` firing N times, once
  per worker, for the same slug) — see "Unverified production gates"
  below.

### Versioned worker contract

Remote tenant execution uses a distinct handler:

```python
# Legacy remote
querysource.remote.query_handler

# Tenant remote (external worker contract)
querysource.remote.tenant_query_handler_v1
```

The tenant handler requires a versioned `owner` envelope:

```python
TenantOwnerEnvelope = {
    "version": 1,  # Literal[1]
    "database_namespace": str,
    "schema": str,
    "table": str,
    "has_program_slug": bool
}
```

### Unsupported-worker errors

| Error code | HTTP status | Description |
|------------|-------------|-------------|
| `invalid_tenant` | 400 | Malformed tenant selector |
| `tenant_not_available` | 404 | Unknown/disallowed/incompatible selector |
| `query_not_found` | 404 | Slug not found in selected store |
| `tenant_store_unavailable` | 503 | Runtime store loss |
| `tenant_write_forbidden` | 403 | Database mutation permission failure |
| `tenant_worker_unsupported` | 502 | Remote worker does not support protocol |

### Unverified production gates

The following are **not** claimed to be verified in this implementation:

- Production DDL deployment automation
- External worker deployment and rollout
- Data migration from public to tenant stores
- Cross-tenant data movement

These remain deployment gates that operators must verify independently.

### Rollback procedure

1. Remove tenant from allowlist: `QuerySource(tenant_allowlist=[...])`
2. Restart QuerySource to refresh registry
3. Clear tenant cache keys: `DEL qs:r2:*` for tenant namespace
4. Verify legacy routes still work: `GET /api/v2/services/queries/{slug}`
5. Monitor scheduler for `tenant_not_available` errors

## Integration evidence

- Tenant registry discovery: `querysource/tenants.py` (`TenantRegistry.discover`/`resolve`)
- Repository boundary: separate persisted/runtime shapes in
  `querysource/repositories/definitions.py` (`DefinitionRepository`),
  built on `querysource/tenant_models.py` (`TenantQueryDefinition`)
- HTTP routes: tenant handlers in `querysource/handlers/tenant.py`
  (`TenantQueryHandler`); definition CRUD in `querysource/handlers/manager.py`
  (`QueryManager`)
- Scheduler integration: qualified job IDs generated in
  `querysource/scheduler/scheduler.py` (`QSScheduler._qualified_job_id`);
  owner envelope threaded through the job callables in
  `querysource/scheduler/jobs.py`
- Cache keys: owner-scoped revision keys in `querysource/cache_identity.py`
  (`definition_revision`/`result_cache_key`)
- Focused regression evidence: `tests/tenants/` (per-task unit/integration
  suites, TASK-716 through TASK-732) — see TASK-732's own completion note
  for exact commands and pass/skip/fail counts; `tests/tenants/
  test_integration.py` is the real, opt-in PostgreSQL/Redis suite and is
  correctly SKIPPED in any environment without
  `QS_TEST_POSTGRES_DSN`/`QS_TEST_REDIS_URL` configured (see "Unverified
  production gates" below).
## OneDrive source for MultiQS (FEAT-159)

`OneDriveSource` downloads one CSV/Excel file from OneDrive. Install the extra with
`uv add "querysource[onedrive]"`.

| Mode | Config | Drive accessed |
|---|---|---|
| App (default) | `auth: app`, `user`, `source.filename` / `source.directory` or `url`, `credentials.*` | The named user's drive, through the app registration (`ONEDRIVE_APP_ID`, `ONEDRIVE_APP_SECRET`, `ONEDRIVE_TENANT_ID`) |
| Delegated | `auth: delegated`, `source.filename` / `source.directory` or `url` | The requesting user's own drive (or the run-as user's, when scheduled), through a linked `onedrive` identity |

App mode reads any user's drive (or any share URL) the app registration can reach, so
treat `auth: app` definitions as admin-authored only. `url` must be `https://`.

For delegated mode the user must have linked a OneDrive identity
(`/api/v1/user/identities/link/onedrive`). Without a usable link the API answers
`409` with `detail.link` pointing to that URL. Scheduled runs use the stored
`scheduler_run_as_user_id` (see the run-as section above).
