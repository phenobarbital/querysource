# QSScheduler — Embedded Query Scheduler

QSScheduler is an embedded APScheduler that runs scheduled queries from
`public.queries` definitions. It is gated behind the `ENABLE_QS_SCHEDULER`
config flag and uses an in-memory job store (jobs rebuild on every restart).

## Job kinds

| Job kind        | Job ID prefix   | Source column(s)                                    | Runtime entry point          |
|-----------------|-----------------|-----------------------------------------------------|------------------------------|
| Single-query    | `query_<slug>`  | `attributes.scheduler`                              | `QS(slug=...).query()`       |
| Multi-query     | `multi_<slug>`  | `attributes.scheduler` + `provider='multi'`         | `MultiQS(slug=...).query()`  |
| Cache refresh   | `cache_<slug>`  | `cache_options` + `is_cached=True`                  | `QS(slug=...).query()`       |

Multi-query slugs do **not** receive a cache-refresh job; sub-slug caches
are written by normal QS execution if `is_cached=True` is set on each
sub-slug row.

## Scheduling a single query

Set `attributes.scheduler` on a `public.queries` row with the default
`provider='db'` (or any single-source driver name):

```sql
UPDATE public.queries
SET attributes = jsonb_set(
    COALESCE(attributes, '{}'::jsonb),
    '{scheduler}',
    '{"schedule_type": "interval", "schedule": {"minutes": 30}}'::jsonb
)
WHERE query_slug = 'my_query';
```

The job registers at startup as `query_my_query` and runs `QS(slug='my_query').query()`
on each tick. The result is discarded (fire-and-forget).

## Scheduling a multi-query

Set `provider = 'multi'` and supply a multi-query JSON payload in `query_raw`:

```sql
UPDATE public.queries
SET attributes  = jsonb_set(
        COALESCE(attributes, '{}'::jsonb),
        '{scheduler}',
        '{"schedule_type": "interval", "schedule": {"hours": 1}}'::jsonb
    ),
    provider    = 'multi',
    query_raw   = '{"queries": {"sub_a": {"slug": "a"}, "sub_b": {"slug": "b"}}}'
WHERE query_slug = 'my_multi';
```

The job registers at startup as `multi_my_multi` and runs the MultiQS
sub-query fan-out end-to-end on each tick. Results are discarded.
The row is excluded from cache-refresh job registration.

## Reserved JSON sub-key

The JSON key `attributes.scheduler.output` is reserved for a future
result-handling patch (see FEAT-092). In v1, QSScheduler parses this
key but ignores it. You may include it today; the scheduler will log a
single `DEBUG` line per startup acknowledging it:

```json
{
  "scheduler": {
    "schedule_type": "interval",
    "schedule": {"hours": 1},
    "output": {"type": "tableOutput"}
  }
}
```

The presence of `output` does **not** change the registered job or its
kwargs. It is forward-compatible — present-day schedulers can include
it harmlessly.

## Misconfiguration WARN

If `provider='multi'` but `query_raw` is empty, plain SQL, or otherwise
not a valid multi-query JSON payload (a dict with a `queries` or `files`
key), the scheduler logs a `WARNING` at startup and registers the job
anyway:

```
WARNING  QSScheduler: Multi-query slug 'my_multi' has query_raw that is
not a multi-query JSON payload — MultiQS will fall back to single-query
mode at runtime.
```

At runtime, MultiQS silently falls back to single-query mode for
non-JSON `query_raw`. This is a known footgun: authors expecting the
sub-query fan-out will see it silently run only the plain SQL.

## Configuration flags

| Flag | Default | Description |
|------|---------|-------------|
| `ENABLE_QS_SCHEDULER` | `False` | Gate: must be `True` for QSScheduler to activate. |
| `QS_SCHEDULER_TIMEZONE` | system | Timezone for all triggers. |
| `QS_SCHEDULER_MAX_INSTANCES` | 1 | Max concurrent firings per job. |
| `QS_SCHEDULER_COALESCE` | `True` | Coalesce missed firings into one. |

No new flag is introduced by multi-query support (FEAT-092).

## Tenant ownership

QSScheduler supports scheduling queries from both legacy (`public.queries`)
and tenant-owned stores. Each scheduled job carries ownership information
that determines which store its query is loaded from.

### Default IDs versus qsj2

For the configured default store (typically `public.queries`), jobs use the
legacy ID format:

- Single-query: `query_<slug>`
- Multi-query: `multi_<slug>`
- Cache refresh: `cache_<slug>`

For tenant stores, jobs use the qualified ID format:

```
qsj2-<kind>-<store_digest>-<encoded_slug>
```

Where:
- `<kind>` is `query`, `multi`, or `cache`
- `<store_digest>` is a URL-safe digest of the store's physical identity
- `<encoded_slug>` is the URL-safe encoding of the query slug

### Owner envelope

Every tenant job carries an owner envelope that identifies the source store:

```python
{
    "version": 1,
    "database_namespace": "querysource",
    "schema": "client_a",
    "table": "queries",
    "contract": "tenant"
}
```

The scheduler validates this envelope against its initialized registry
on deserialization. If the store is no longer available, the job fails
with `tenant_not_available`.

### Selected-owner sync

When a management mutation changes a scheduled query (update/delete),
the scheduler synchronizes only the affected owner's jobs. A sync
failure is reported in the response header:

```
X-QS-Scheduler-Sync: failed
```

This header indicates the database mutation succeeded but scheduler
synchronization failed. The job may continue running with stale data
until the next restart or manual refresh.

### Failure header

If scheduler synchronization fails after a management mutation, the
response includes:

```
X-QS-Scheduler-Sync: failed
```

Check logs for details. The mutation is **not** rolled back — the database
change persists even if the scheduler fails to update.

### Restart semantics

The scheduler registry is rebuilt on every restart. To change scheduled
jobs for a tenant:
1. Update the query definition in the tenant's `queries` table
2. Restart the QuerySource to rebuild the scheduler registry

There is no runtime registry refresh — restart is required for any
changes to the tenant registry or allowlist.

## Troubleshooting

**All jobs are missing after startup**

If the database pool fails to connect at scheduler startup, all job
registration is silently skipped and the scheduler logs:

```
ERROR  QSScheduler: Failed to query schedulable rows: <error detail>
```

Verify that `default_dsn` is correctly configured and that the PostgreSQL
server is reachable before the aiohttp app starts.

**Tenant jobs fail with tenant_not_available**

The tenant store is no longer in the registry. This can happen if:
- The tenant was removed from the allowlist
- The tenant schema was dropped
- The registry was rebuilt without the tenant

Verify the tenant is still in the allowlist and the schema exists.

**Scheduler sync failed header on management update**

The database mutation succeeded but the scheduler could not update
the job. Check logs for the underlying error. The job may need a
manual restart.

## Run history (FEAT-181)

### Storage, retention and packaging

Run history is stored only in the Amazon DocumentDB collection
`qs_scheduler_runs`, in `QS_SCHEDULER_HISTORY_DATABASE` (which defaults to
`DOCUMENTDB_DATABASE`). PostgreSQL stores scheduler configuration, including
the durable pause flag, but it does not store run history. The `scheduler-history`
optional extra provides the MongoDB dependencies:

```bash
uv sync --extra scheduler-history
```

If your checkout's `pyproject.toml` does not declare that extra, install
`motor` and `pymongo` directly. Without them run history is disabled.

The connection uses the `DOCUMENTDB_*` settings and always asks for a replica
set named `rs0`, the name Amazon DocumentDB uses. A standalone MongoDB, or a
replica set with another name, is refused. To use your own MongoDB, start it
with `--replSet rs0` and initiate the replica set. TLS is on by default; set
`DOCUMENTDB_USE_SSL=false` for a server without it.

> **Warning:** single execution depends on run history. Without it, workers run
> jobs without claiming them, so with several workers **each job runs once per
> worker**:
>
> - **History disabled:** `QS_SCHEDULER_HISTORY` is `false`, or the dependencies
>   are missing (the startup log then says `run history disabled`). This lasts
>   until the worker is restarted with history enabled, and sends no alert.
> - **Store unavailable:** it is unreachable or refuses the connection, at
>   startup or later. Each job that runs logs an error and sends a rate-limited
>   `history unavailable` alert. Every claim tries to connect again, so workers
>   go back to single execution when the store returns, without a restart.
>
> If you run without DocumentDB on purpose, set `QS_SCHEDULER_HISTORY=false` to
> avoid the alerts and the claim timeout on every job.

Each run has a unique occurrence ID for scheduled executions or a UUID4 for a
manual run. DocumentDB creates the TTL index on `created_at` with
`QS_SCHEDULER_HISTORY_TTL_DAYS * 86400` seconds (90 days by default), plus
indexes for job and slug history reads. TTL deletion is performed by
DocumentDB's background monitor, so retention is approximate: a document is
not guaranteed to disappear at the exact 90-day boundary. There is no purge
job, cron task, or startup cleanup.

### Configuration

| Key | Default | Description |
|-----|---------|-------------|
| `QS_SCHEDULER_HISTORY` | `true` | Enable run history. |
| `QS_SCHEDULER_HISTORY_DATABASE` | `DOCUMENTDB_DATABASE` | DocumentDB database. |
| `QS_SCHEDULER_HISTORY_COLLECTION` | `qs_scheduler_runs` | Run collection. |
| `QS_SCHEDULER_HISTORY_TTL_DAYS` | `90` | TTL retention in days. |
| `QS_SCHEDULER_HISTORY_QUEUE` | `1000` | Per-worker writer queue size. |
| `QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT` | `5` seconds | Shutdown drain bound. |
| `QS_SCHEDULER_CLAIM_TIMEOUT` | `2.0` seconds | Maximum claim wait before fail-open. |
| `QS_SCHEDULER_HISTORY_READ_TIMEOUT` | `3.0` seconds | Maximum history-read wait. |
| `QS_SCHEDULER_RUN_TIMEOUT` | `21600` seconds | Age after which a running read is reported as `abandoned`. |
| `QS_SCHEDULER_SLOT_LOOKBACK` | `86400` seconds | Scheduled-slot lookback window. |
| `QS_SCHEDULER_INTERVAL_ANCHOR` | `2000-01-01T00:00:00` | Default interval `start_date`. |
| `QS_SCHEDULER_ERROR_MAX` | `4000` | Maximum stored error characters. |
| `QS_SCHEDULER_NOTIFY` | `telegram` | Default alert provider: `telegram`, `email`, `slack`, or `none`. |
| `QS_SCHEDULER_ALERT_COOLDOWN` | `600` seconds | Rate limit for history-unavailable alerts. |
| `QS_SCHEDULER_ALERT_EMAILS` | unset | Comma-separated recipients for email alerts. |
| `QS_SCHEDULER_ALERT_SLACK_CHANNEL` | `SLACK_DEFAULT_CHANNEL` | Slack alert channel, falling back to `SLACK_DEFAULT_CHANNEL`. |
| `EVENT_CHAT_BOT` / `EVENT_CHAT_ID` | unset | Telegram alert credentials. |
| `QS_SCHEDULER_ALERT_URL` | unset | Optional Concierge URL included in alerts. |

### Fire-and-forget and single execution

Finish, missed, skipped, and abandoned history updates are fire-and-forget.
They are placed with `put_nowait` onto a bounded per-worker queue and drained
by one background writer. A full queue drops the event and logs a rate-limited
warning; writer errors never propagate into the job. Shutdown drains the queue
for at most `QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT`.

The claim is the only awaited history write. At fire time, a worker derives the
latest scheduled slot, then inserts a `running` document whose unique ID is
`<job_id>|<scheduled_for ISO-8601 UTC>`. The worker that inserts it runs the
occurrence; a duplicate key means another worker already owns it. This gives
one execution across workers and hosts. If the claim times out or the history
store returns another error, the scheduler fails open: it logs an error,
schedules an alert, and runs the job untracked so history cannot block work.
During a history outage, duplicate executions are therefore possible. If history
is disabled, no claims are made at all; see the warning in
[Storage, retention and packaging](#storage-retention-and-packaging).

### Run now and history endpoints

Run a job on demand with:

```http
POST /api/v1/qs/scheduler/jobs/query_daily_sales/run
```

The response is `202` with the running manual run ID:

```json
{"run_id": "8b7f3b3d2c2d4d0b9f1d8f6c2a8e7c11", "status": "running"}
```

If another manual run is active, the response is `409`:

```json
{"error_code": "run_in_progress", "run_id": "8b7f3b3d2c2d4d0b9f1d8f6c2a8e7c11"}
```

The history API is available at these paths:

```http
GET /api/v1/qs/scheduler/jobs?...
GET /api/v1/qs/scheduler/jobs/{job_id}/runs?status=&since=&until=&limit=50&offset=0
GET /api/v1/qs/scheduler/runs?slug=&job_id=&status=&since=&until=&limit=&offset=
GET /api/v1/qs/scheduler/runs/{run_id}
PATCH /api/v1/qs/scheduler/jobs/{job_id}
```

Run-list endpoints return newest-first `{runs, total, limit, offset}` and cap
`limit` at 200. A single-run response includes its complete `error` and
`details`. `GET /jobs` adds `paused` and `last_run` to each job, and
`history_available` to the response envelope. When history is disabled or a bounded read times out, history reads
return `503 {"error_code": "history_unavailable"}`; `GET /jobs` still returns
with `last_run: null` and `history_available: false`. Unknown jobs and runs
return `404`; run now returns `503 {"error_code": "history_unavailable"}` when
it cannot claim a run.

### Durable pause and alerts

`PATCH /api/v1/qs/scheduler/jobs/{job_id}` persists the scheduler pause on the
slug definition at `attributes.scheduler.paused`, together with
`paused_by`, `paused_at`, and the optional `pause_reason`. Every worker reads
that definition at fire time and skips a paused occurrence; the job itself stays
scheduled, so a resume takes effect on every worker at its next fire, without a
restart. The pause applies to every job of the slug, including its cache refresh.
`GET /jobs` reads `paused` from the definition (and then reports
`next_run_time: null`); if that read fails it reports only this worker's local
state. Unrelated definition patches preserve
the stored pause fields, so a request that omits them cannot silently resume a
job. This durable pause is distinct from FEAT-176's transient in-memory move
pause.

Failures send one alert per failed occurrence through the configured async
provider. A job-level `attributes.scheduler.notify` override takes precedence
over `QS_SCHEDULER_NOTIFY`, including when the global value is `none`. Telegram uses `EVENT_CHAT_BOT` and `EVENT_CHAT_ID`;
email uses the comma-separated `QS_SCHEDULER_ALERT_EMAILS`; Slack uses
`QS_SCHEDULER_ALERT_SLACK_CHANNEL` and falls back to `SLACK_DEFAULT_CHANNEL`.
Send failures are logged and never raised. Fail-open history-unavailable alerts
are rate-limited by `QS_SCHEDULER_ALERT_COOLDOWN`.

### Interval anchor

An interval schedule without an explicit `start_date` uses
`QS_SCHEDULER_INTERVAL_ANCHOR`, so every worker derives the same occurrence
slots. Adding this anchor changes the phase of existing interval jobs: their
future firing times may shift to the anchor's phase. An explicit `start_date`
is preserved.
