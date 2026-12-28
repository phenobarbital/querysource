---
id: F032
query_id: "Q049"
type: read
intent: "Describe API doc."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-032]
---

# F032 — docs/DESCRIBE_API.md: access table per principal kind, ABAC actions, columns endpoint contract, config keys

## Summary

271-line doc for FEAT-148. Fixes the principal table (superuser / programs / authz / no_programs / none -> SQL pre-filter and status codes; `none` gets 401 on every describe route before any DB access), the ABAC actions (`slug:list`, `slug:describe`, `slug:describe_raw`, each with an optional `slug:execute` fallback controlled by `QS_DESCRIBE_EXECUTE_FALLBACK`), the `/columns` contract ("typed output columns of a query slug without executing it", `columns_source: prepare`), tenant-scoped variants and the config keys `QS_DESCRIBE_MAX_SCAN=10000`, `QS_DESCRIBE_ADMIN_GROUPS=admin,superuser`, `QS_DESCRIBE_COLUMNS_TIMEOUT=5`, `QS_DESCRIBE_EXECUTE_FALLBACK=true`.

## Citations

- path: `docs/DESCRIBE_API.md`
  lines: 7-13
  symbol: `Access rules table`
  excerpt: |
    | Principal Kind | Condition | SQL Pre-filter | Notes |
    |---|---|---|---|
    | `superuser` | `userinfo["superuser"] is True` | None | ABAC still applies |
    | `programs` | Non-empty normalized `userinfo["programs"]` | `lower(program_slug) = ANY($1::text[])` with `programs ∪ {'default'}` | Lowercase both sides |
    | `authz` | No session, `QS_PBAC_ALLOW_SESSIONLESS_AUTHZ` and `request[AUTHZ_BACKEND_KEY]` | None | Synthetic identity `{'username': 'authz:<backend>', 'groups': ['authorized', backend]}` |
    | `no_programs` | Session present, `programs` missing or empty, not superuser | Deny all (list `204`, detail/columns `404`) | `default` is **not** granted |
    | `none` | No session, no sessionless authz | — | `401` on every describe route, before any DB access |

- path: `docs/DESCRIBE_API.md`
  lines: 15-21
  symbol: `ABAC Actions`
  excerpt: |
    - **List (`GET /api/v1/queries/describe`):** Requires `slug:list` or `slug:execute`.
    - **Detail (`GET /api/v1/queries/{slug}/describe`):** Requires `slug:describe` or `slug:execute`. Denials return `404` to prevent enumeration.
    - **Columns (`GET /api/v1/queries/{slug}/columns`):** Requires `slug:describe` or `slug:execute`. Denials return `404`.
    - **Raw Query (`query_raw`):** Requires `slug:describe_raw`.
    - **Admin Fields:** Gated by `userinfo.superuser` or a session group in `QS_DESCRIBE_ADMIN_GROUPS` (default `admin,superuser`).
    # (excerpt = lines 16-20)

- path: `docs/DESCRIBE_API.md`
  lines: 23-24
  symbol: `PBAC Disabled`
  excerpt: |
    ### PBAC Disabled
    When PBAC is disabled (i.e., `app['security']` is absent), ABAC checks are no-ops that allow access, mirroring `_enforce_pbac`. The program pre-filter and the `401` rule still apply.

- path: `docs/DESCRIBE_API.md`
  lines: 141-160
  symbol: `GET /api/v1/queries/{slug}/columns`
  excerpt: |
    ```json
    {
      "slug": "active_users",
      "columns": [
        {"name": "id", "type": "integer"},
        {"name": "username", "type": "varchar"},
        {"name": "created_at", "type": "timestamp"}
      ],
      "columns_source": "prepare",
      "warnings": []
    # (excerpt = lines 149-158)

- path: `docs/DESCRIBE_API.md`
  lines: 266-271
  symbol: `Configuration`
  excerpt: |
    | Configuration Key | Default Value | Description |
    |---|---|---|
    | `QS_DESCRIBE_MAX_SCAN` | `10000` | The maximum number of query slugs scanned during list pagination. |
    | `QS_DESCRIBE_ADMIN_GROUPS` | `admin,superuser` | Comma-separated list of session groups granted access to admin-only fields. |
    | `QS_DESCRIBE_COLUMNS_TIMEOUT` | `5` | Timeout in seconds for preparing statements to fetch column metadata. |
    | `QS_DESCRIBE_EXECUTE_FALLBACK` | `true` | When `false`, describe list/detail/columns no longer accept `slug:execute` as a fallback for `slug:list` / `slug:describe` (FEAT-182). |

## Notes

- The doc example shows type names such as `integer`, `varchar`, `timestamp`, while `pgProvider.describe_columns` returns `a.type.name` from the prepared statement (asyncpg names such as `int4`/`timestamptz`) — the exact strings must be checked on a live prepare before building the Edm map.
- Denials return 404 "to prevent enumeration"; OData clients expect 401/403 — an explicit decision is needed for the OData routes (401 challenge is mandatory for the Entra flow).
- Sections not excerpted: list endpoint L26-63, detail L65-139, vocabulary L162-200, tenant-scoped L202-260.
