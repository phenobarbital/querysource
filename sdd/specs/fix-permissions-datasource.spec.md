---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, permissions, datasources, pbac, audit-log]
docs:
  policy: none
---

# Feature Specification: Protect public.datasources and its credentials

**Feature ID**: FEAT-185
**Date**: 2026-12-24
**Author**: Jesus Lara
**Status**: approved
**Target version**: 5.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

Any caller who reaches `/api/v1/datasource` can create rows in `public.datasources`.
`DatasourceView.put`, `.post` and `.delete` are protected only by `_check_datasource_read`, which has two gaps:

1. **PBAC disabled**: when `app['security']` is absent the check returns immediately, so there is no authorization at all.
2. **PBAC enabled**: the check evaluates the **read** action (`datasource:read`). Permission to read is
   permission to write and delete.

The class is decorated with `@user_session()`, which attaches the session but never rejects a request.
A datasource row holds credentials and a connection target, and a successful write also replaces the live driver in
`DATASOURCES`, so an unauthorized write can redirect queries. Denials today are logged at INFO, without the user.

The same table can be written without the view, using the read-write `DB*` credentials:

| Path | Why it can write |
|---|---|
| MultiQuery `Table` and `TableOutput` | Accept any schema and table, and are not in `WRITE_DESTINATIONS`, so they need no write grant |
| MultiQuery `TableDelete`, `ExecuteSQL`, pre/post-hooks | Need `datasource:use` on `pg_admin`, but only when PBAC is on; any table is accepted |
| Raw queries and stored slugs | SQL runs as given; read-only only if the resolved credentials are (`pg_admin` and named datasources need not be) |
| `VariablesService` | Interpolates request values into SQL and runs it with `DB*`. `conn.execute(sql)` without arguments accepts several statements, so a value can append an `INSERT` |

Finally, credentials leak in responses. GET is redacted, but PUT and POST return the stored record and echo the attributes in
errors, and `DatasourceDrivers.check_credentials` returns the submitted parameters. The redaction helper itself misses some shapes (§2).

### Goals
- Only members of `superuser`, `admin` or `dba` can create, update or delete datasources through the API (PUT, POST, DELETE), with PBAC on or off.
- No other QuerySource path can write to `public.datasources`: destinations, guarded SQL, raw queries, slugs, variables.
- Every rejected attempt emits one WARNING log line.
- A `dba` user can write with PBAC enabled, through a shipped default policy.
- No datasource endpoint returns a password, token or DSN secret, in success or error responses.

### Non-Goals (explicitly out of scope)
- GET authorization: `_check_datasource_read` and list filtering are unchanged.
- PATCH: it raises `NotImplementedError` and writes nothing. Whoever implements it must add the gate.
- Reading `public.datasources` through raw SQL, which returns credentials in clear text (see §8).
- Encrypting credentials at rest.
- A new PBAC action such as `datasource:manage`, and making the group list or the protected table list configurable.
- Broader authorization or cleanup of `VariablesService`: only its SQL construction changes.

---

## Governing Decisions

Decision audit not configured in this repository.

---

## 2. Architectural Design

### Overview

The feature has three layers: a group gate on the API, a block on every other write path, and redaction of responses.

#### Group gate

A new decorator, `allow_groups(*groups)`, is applied to `put`, `post` and `delete` with `superuser`, `admin` and `dba`.
It runs before the request body is read and before any database connection is opened.

1. Resolve the session with the existing `get_request_session`.
2. Extract groups from the session userinfo, falling back to the decoded `user` object.
3. Allow when a group matches (case-insensitive), or when `superuser` is an allowed group and the userinfo has
   `superuser` or `is_superuser` set to exactly `True`.
4. Otherwise log a WARNING and raise **401** when there is no identity, or **403** when the identity lacks the group.

The gate fails closed: a missing session system, malformed groups or an undecodable user all mean deny.

**navigator-auth's `allowed_groups` is not used**, for reasons verified on the installed 0.29.0:
- On a view method it takes `args[-1]`, which is the view and not the request, and fails with
  `AttributeError: 'V' object has no attribute 'method'`.
- On the class it would restrict GET too, and it replaces the class with a function.
- It answers 401 to authenticated users, ignores the `superuser` flag and logs nothing.

**PBAC still applies after the group gate.** `_check_datasource_read` stays in the three methods. The default
`admin_full_access` policy covers `superuser` and `admin` only, so a `dba` would pass the group gate and then get 403.
A new `dba_datasource_management` policy in `policies/defaults.yaml` grants `dba` the read and list actions.

| Caller | PBAC off | PBAC on (shipped policies) |
|---|---|---|
| No session | 401 + WARNING | 401 + WARNING |
| Authenticated, other group | 403 + WARNING | 403 + WARNING |
| `admin` | allowed | allowed |
| `dba` | allowed | allowed |
| `superuser` group | allowed | allowed |
| `superuser: True` flag without the group | allowed by the gate | gate passes, then PBAC policies decide |

#### Protected table

`public.datasources` becomes a protected table: **outside `DatasourceView`, writes are rejected for everyone**, including the three
groups. Scheduled jobs, threads and remote workers often carry no user identity, so a group check there would be unreliable, and
authorized users already have the API. Two checks implement it:

- **Structured targets** (`Table`, `TableOutput`, `TableDelete`): the schema and table are checked when the destination is built.
- **SQL text** (guarded SQL, raw queries, slugs, stored variable SQL): a statement is rejected when it contains both the identifier
  `datasources` and a write keyword.

The SQL check is a conservative text match, not a parser. It can reject a harmless statement, for example a write to a
`datasources` table in another schema or a string literal with that word. It cannot see writes hidden in existing functions or
views, or in dynamically built SQL. The database grant in Module 3 is the backstop for those cases.

`VariablesService` moves to bound parameters, which removes the injection instead of filtering it.

#### Redaction

All datasource responses go through `_redact_datasource`. Verified gaps that it must close:
- key matching is case-sensitive (`Password` passes through) and ignores nested dicts;
- `params` is never redacted, and `access_key` and `secret_key` are not in `_SECRET_KEYS`;
- a DSN password containing `@` is only partly masked, and a DSN with an empty username is not masked.

### Component Diagram
```
PUT/POST/DELETE /api/v1/datasource[s]
  → @user_session()                     (existing)
  → @allow_groups("superuser", "admin", "dba")   (new) ── denied → WARNING + 401/403
  → _check_datasource_read()            (existing, PBAC)
  → DataSource insert/update/delete
  → _redact_datasource() → response

MultiQS Output: Table / TableOutput / TableDelete → ensure_table_writable() ── rejected → WARNING + OutputError
ExecuteSQL, pre/post-hooks → guard_statements() ─┐
Raw queries, slugs → provider/executor query() ──┼→ ensure_sql_writable() ── rejected → WARNING + error
VariablesService stored SQL ─────────────────────┘
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatasourceView.put/post/delete` | modifies | decorator only; bodies unchanged |
| `get_request_session` | uses | memoized session lookup |
| `policies/defaults.yaml` | extends | one additional policy |
| `guard_statements` | extends | covers `ExecuteSQL` and source hooks at once |
| `sqlProvider`, `dbProvider`, `defaultProvider`, `Executor`, `QueryObject` | modifies | check before opening the connection |
| `TableDestination`, `TableDeleteDestination`, `TableOutput` | modifies | target check in the constructor |
| `VariablesService` | modifies | bound parameters |
| `DatasourceDrivers.check_credentials` | modifies | redacted `args` |

### Data Models
None.

### New Public Interfaces
```python
def allow_groups(*groups: str) -> Callable[[ViewMethod], ViewMethod]: ...
def ensure_table_writable(schema: str | None, table: str, *, source: str) -> None: ...
def ensure_sql_writable(sql: object, *, source: str) -> None: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: group gate | yes | signature, allow rules, status codes and log fields fixed below | — |
| M2: view wiring | yes | constant and three decorator lines | — |
| M3: policy and docs | yes | policy content fixed below | — |
| M4: protected table, SQL paths | yes | match rules, error type and call sites fixed below | — |
| M5: protected table, destinations | yes | rules and call sites fixed below | — |
| M6: variables SQL | yes | parameter rules fixed below | — |
| M7: redaction | yes | rules and call sites fixed below | — |

### Module 1: Group gate
- **Path**: `querysource/auth/group_gate.py` (new)
- **Responsibility**: Group authorization for class-based view methods, with a warning on every denial.
- **Depends on**: existing `querysource/auth/request_gate.py`
- **Interface Skeleton**:
  ```python
  # querysource/auth/group_gate.py  (new)
  from navigator_session import AUTH_SESSION_OBJECT   # verified: navigator_session/__init__.py:27
  from .request_gate import get_request_session       # verified: querysource/auth/request_gate.py:27

  logger = logging.getLogger(__name__)
  ViewMethod = Callable[..., Awaitable[web.StreamResponse]]

  def allow_groups(*groups: str) -> Callable[[ViewMethod], ViewMethod]:
      """Restrict a class-based view method to members of any of the given groups.

      Matching is case-insensitive on whole names. The "superuser" group is also satisfied by a
      userinfo superuser/is_superuser value that is exactly True. Denials log one WARNING.

      Raises:
          ValueError: At decoration time, when no non-blank group is given.
          web.HTTPUnauthorized: The request carries no user identity.
          web.HTTPForbidden: The user belongs to none of the groups.
      """
  ```
- **Group extraction**: accept list, tuple, set or frozenset; a bare string is **one** group (never iterate or
  substring-match it); anything else is empty. Use `session.decode("user").groups` (`.group`, then `.group_name`) only
  when userinfo has no `groups` key.
- **Identity**: absent when the session is `None`, or has neither a non-empty userinfo dict nor a decodable user.
- **Log contract**: one WARNING starting `Unauthorized access attempt`, with method, path, remote address, user
  (username, then user_id, then `anonymous`), user groups and required groups. Use lazy `%` arguments and `%r` for every
  request- or user-derived value, so encoded newlines cannot forge log lines. Never log the body, headers or query string.

### Module 2: Datasource view wiring
- **Path**: `querysource/datasources/handlers/datasource.py` (modify)
- **Responsibility**: Apply the gate to the three write methods.
- **Depends on**: Module 1 (`allow_groups`)
- **Interface Skeleton**:
  ```python
  from ...auth.group_gate import allow_groups
  DATASOURCE_WRITE_GROUPS: tuple[str, ...] = ("superuser", "admin", "dba")

  class DatasourceView(BaseView):                 # verified: datasource.py:186
      @allow_groups(*DATASOURCE_WRITE_GROUPS)
      async def put(self): ...                    # verified: datasource.py:444
      @allow_groups(*DATASOURCE_WRITE_GROUPS)
      async def delete(self): ...                 # verified: datasource.py:583
      @allow_groups(*DATASOURCE_WRITE_GROUPS)
      async def post(self): ...                   # verified: datasource.py:669
  ```

### Module 3: Default policy and documentation
- **Path**: `policies/defaults.yaml`, `policies/HARDENING.md`, `CHANGES.rst` (modify)
- **Responsibility**: Let `dba` through PBAC; document the restriction, the upgrade step and the database grant.
- **Depends on**: none
- **Policy contract**:
  ```yaml
  - name: dba_datasource_management
    effect: allow
    description: "DBA group may read and list datasources; writes are also gated by group."
    resources: ["datasource:*"]
    actions: ["datasource:read", "datasource:list"]
    subjects:
      groups: [dba]
    priority: 50
  ```
  It is deliberately not `enforcing`, so sites can restrict it with a higher-priority policy.
- **Documented grant** (not run automatically): the read-only role should have no write access to the table.
  ```sql
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.datasources FROM <PG_USER>;
  ```

### Module 4: Protected table, SQL paths
- **Path**: `querysource/interfaces/protected_tables.py` (new); `querysource/interfaces/guarded_sql.py`,
  `querysource/providers/sql.py`, `querysource/providers/db.py`, `querysource/providers/default.py`,
  `querysource/queries/executor.py`, `querysource/queries/obj.py` (modify)
- **Responsibility**: Reject SQL that could write to a protected table.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # querysource/interfaces/protected_tables.py  (new; imports only the stdlib and querysource.exceptions)
  PROTECTED_TABLES: frozenset[tuple[str, str]] = frozenset({("public", "datasources")})

  class ProtectedTableError(QueryException):          # verified: querysource/exceptions.py:6
      """Write to a protected table rejected."""
      default_code = 403

  def ensure_table_writable(schema: str | None, table: str, *, source: str) -> None:
      """Reject a structured write target. Logs a WARNING and raises ProtectedTableError."""

  def ensure_sql_writable(sql: object, *, source: str) -> None:
      """Reject SQL that may write to a protected table; non-str values are ignored.

      Logs a WARNING and raises ProtectedTableError.
      """
  ```
- **SQL rule** (case-insensitive, over the whole text): reject when it has a write keyword as a whole word **and** either a
  protected table name as a whole word or a `U&"` identifier. Write keywords: `insert`, `update`, `delete`, `merge`, `into`,
  `truncate`, `alter`, `drop`, `copy`, `create`, `grant`, `revoke`, `do`, `call`, `execute`. Plain reads pass.
- **Table rule**: trim, strip double quotes and lowercase both names; an empty schema means `public`. Reject a protected pair.
  Also reject a name containing an inner quote, `;`, `--` or `/*`, because `Table` interpolates names into DDL.
- **Log contract**: `Protected table write rejected` with source and table. Never log the SQL text; it may contain credentials.
- **Call sites**: in the providers, `Executor` and `QueryObject`, call it **before** the `try` block and the connection, because their
  `except Exception` would turn the 403 into a generic error. In `guard_statements`, check each script and re-raise as
  `GuardedSQLError(category="data")`.

### Module 5: Protected table, destinations
- **Path**: `querysource/queries/multi/destinations/table.py`, `querysource/queries/multi/destinations/table_delete.py`,
  `querysource/outputs/tables/TableOutput/table.py` (modify)
- **Responsibility**: Reject protected targets when the destination is constructed.
- **Depends on**: Module 4 (`ensure_table_writable`)
- **Contract**: convert the error to `OutputError(..., category="data")`. For `Table` check only the `postgresql` driver; for
  `TableOutput` check the `postgresql`, `postgres` and `sqlalchemy` flavors. `TableOutput` must also check
  `sql_options["schema"]`, which overrides `schema` at write time (`TableOutput/table.py:73-74`).

### Module 6: Variables SQL
- **Path**: `querysource/handlers/variables.py` (modify)
- **Responsibility**: Bind every request value as a parameter; check stored SQL.
- **Depends on**: Module 4 (`ensure_sql_writable`)
- **Contract**: use `$n` parameters in `get_variables`, `get_program_id`, both UPDATEs in `update_variables` and both UPDATEs in `post`.
  Pass `raw_value` as `str(value)` to keep today's stored text, and compare `module_id::text = $n` because asyncpg does not cast
  strings to integer columns. Call `ensure_sql_writable` on `attributes["sql"]` and on the SELECT built from `attributes["table"]`.

### Module 7: Redaction
- **Path**: `querysource/datasources/handlers/datasource.py`, `querysource/datasources/handlers/utils.py` (modify)
- **Responsibility**: Keep secrets out of every datasource response.
- **Depends on**: Module 2 (same file)
- **Interface Skeleton**:
  ```python
  def _redact_datasource(record: dict) -> dict:       # verified: datasource.py:48; signature unchanged
      """Return a deep-redacted copy: secret keys at any depth of credentials and params, and the DSN password."""
  ```
- **Rules**: match keys case-insensitively, recursing into dicts and lists; add `access_key` and `secret_key` to `_SECRET_KEYS`;
  mask a DSN up to the last `@` of its authority, also with an empty username. Do not mutate the input. Keep `(hidden)` and `****`.
- **Call sites**: the 201 response of PUT; the 201 and 202 responses of POST when the result is a record; `args` in
  `check_credentials` (flat driver parameters, so redact them as a credentials dict and mask `dsn`). Error responses must stop
  echoing the attributes and `ex.payload`: name the datasource and the invalid fields only. In the generic insert error, log the
  exception and return a fixed message.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_allows_each_group` | M1 | `superuser`, `dba` and `DBA` reach the method; arguments and result pass through |
| `test_superuser_flag` | M1 | `True` allows; `"true"` and `1` do not; the flag does not count if `superuser` is not an allowed group |
| `test_denies_other_group` | M1 | 403, method not awaited, exactly one WARNING with the contract fields |
| `test_denies_without_identity` | M1 | no session, empty session and missing session system each give 401 + WARNING |
| `test_group_shapes` | M1 | `"dba"` allows; `"ex_dba_revoked"`, `None` and a dict deny without a 500 |
| `test_user_object_fallback` | M1 | groups come from the decoded user when userinfo has no `groups` |
| `test_log_is_single_line` | M1 | newlines in the path or username do not create extra log lines |
| `test_requires_a_group` | M1 | `allow_groups()` raises `ValueError` |
| `test_dba_policy` | M3 | the policy exists and grants exactly read and list to `dba` |
| `test_sql_rejects_writes` | M4 | INSERT, UPDATE, DELETE, CTE writes, `SELECT INTO`, TRUNCATE, ALTER, CREATE VIEW; quoted, unqualified, mixed-case, commented and `U&"` names |
| `test_sql_allows` | M4 | reads of the table, writes to other tables, `my_datasources`, non-str input |
| `test_guard_statements_protected` | M4 | `GuardedSQLError` with category `data`; covers `ExecuteSQL` and hooks |
| `test_query_paths_reject` | M4 | each provider, `Executor` and `QueryObject` raise before connecting, and the 403 code survives |
| `test_destinations_reject` | M5 | all three destinations, default schema, quoted and mixed-case names, `sql_options` override, `;` in a name |
| `test_destinations_allow` | M5 | other tables, and BigQuery or MySQL targets with the same name |
| `test_variables_bound` | M6 | an injection payload reaches the driver as a parameter and never in the SQL text |
| `test_variables_stored_sql` | M6 | stored SQL that writes to the table is not run |
| `test_redaction_gaps` | M7 | each gap listed in §2, without mutating the input |
| `test_responses_have_no_secret` | M7 | a marker password is absent from PUT, POST and `check_credentials` bodies, for success and every error branch |

### Integration Tests

| Test | Description |
|---|---|
| `test_write_denied` | PUT, POST and DELETE over HTTP, PBAC off: 401 without session, 403 for `analysts`; `get_connection` never called |
| `test_write_allowed` | `superuser`, `admin` and `dba` reach the mocked persistence layer, PBAC off and on |
| `test_dba_with_shipped_policy` | `dba` passes `_check_datasource_read` with a real evaluator loading `policies/defaults.yaml` |
| `test_get_not_gated` | GET by a non-member is not rejected by the group gate |

### Validation Contract

tests:
- tests/auth/test_group_gate.py
- tests/datasources/test_datasource_view_write_gate.py
- tests/datasources/test_datasource_view_pbac.py
- tests/integration/test_datasource_endpoint.py
- tests/unit/test_datasource_redaction.py
- tests/policies/test_default_policies_load.py
- tests/test_protected_tables.py
- tests/test_guarded_sql.py
- tests/test_source_hooks.py
- tests/test_destination_execute_sql.py
- tests/test_destination_table.py
- tests/test_destination_table_delete.py
- tests/test_table_output_postgres.py
- tests/handlers/test_variables_sql.py
markers: none

### Test Data / Fixtures

Patch `get_session` where each module binds it: `navigator_auth.decorators`, `querysource.auth.request_gate` and
`querysource.datasources.handlers.datasource`. Session userinfo lives under `session[AUTH_SESSION_OBJECT]`; the flat
dicts in `tests/integration/test_pbac_listing.py` do not have that shape. No live database is needed.

---

## 5. Acceptance Criteria

- [ ] PUT, POST and DELETE on every `DatasourceView` route return 403 to an authenticated user outside `superuser`, `admin` and `dba`, with PBAC on and off.
- [ ] The same requests without a user identity return 401.
- [ ] A denied request opens no database connection and leaves `DATASOURCES` unchanged.
- [ ] Each denial emits exactly one WARNING with user, method, path, remote address, user groups and required groups, and no payload or credentials.
- [ ] `superuser`, `admin` and `dba` members can create, update and delete, with PBAC off and with PBAC on using the shipped policies.
- [ ] `Table`, `TableOutput`, `TableDelete`, `ExecuteSQL`, hooks, raw queries and slugs reject writes that name `public.datasources`, for any user and with PBAC on or off; each attempt logs a WARNING without the SQL text.
- [ ] Reads of `public.datasources` and writes to other tables keep working on those paths.
- [ ] No SQL in `variables.py` interpolates a request value, and an injection payload is stored as plain text.
- [ ] No response from `DatasourceView` or `DatasourceDrivers.check_credentials` contains a submitted or stored secret.
- [ ] GET keeps its status codes and shape; only additional secrets are hidden.
- [ ] `CHANGES.rst` and `policies/HARDENING.md` state the new restrictions, the protected table, the policy to add to custom policy directories and the recommended `REVOKE`.
- [ ] All tests in the Validation Contract pass, and `ruff check` reports no new findings in the changed files.

---

## 6. Codebase Contract

### Verified Imports
```python
from navigator_session import AUTH_SESSION_OBJECT, SessionData, get_session
from navigator_auth.decorators import is_authenticated, user_session   # datasource.py:18-21
from querysource.auth.request_gate import get_request_session          # request_gate.py:27
from querysource.datasources.handlers.datasource import DatasourceView  # handlers/__init__.py:2
```

### Existing Class Signatures
```python
# querysource/auth/request_gate.py
async def get_request_session(request, *, logger, session_getter=None) -> SessionData | None:  # line 27
    # memoizes on request['user_session']; returns None when the session system is missing

# querysource/datasources/handlers/datasource.py
async def _check_datasource_read(request: web.Request, logger=None) -> None:  # line 84
    # no-op without app['security']; 404 without session or evaluator; 403 on deny

@user_session()                                  # line 185
class DatasourceView(BaseView):                  # line 186
    def get_connection(self): ...                # line 247
    async def get(self) -> web.Response: ...     # line 291
    async def put(self): ...                     # line 444, insert at 537
    async def delete(self): ...                  # line 583
    async def post(self): ...                    # line 669, update at 805, insert at 808
    async def patch(self): ...                   # line 832, NotImplementedError
```

```python
# querysource/interfaces/guarded_sql.py
class GuardedSQLError(QueryException): ...          # line 28; __init__(message, *, category); "data" → 422, "infra" → 500
def guard_statements(sql: Union[str, List[str]]) -> List[str]: ...   # line 37; used by ExecuteSQL and build_hooks

# querysource/exceptions.py
class QueryException(Exception): ...                # line 6; __init__(message, code=None, **kwargs); default_code = 500
class OutputError(QueryException): ...              # line 127; __init__(message="", code=None, *, step_name=None, category=None, **kwargs)

# SQL execution sites: providers/sql.py:252, providers/db.py:29, providers/default.py:123 (self._query),
#   queries/executor.py:148,177,183,188 (self._query.query), queries/obj.py:247 (self._qs.query)
# Destination constructors: destinations/table.py:220, destinations/table_delete.py:89, outputs/tables/TableOutput/table.py:20
# handlers/variables.py: get_db() uses default_dsn (line 17); interpolated SQL at 28-32, 41, 149, 160, 182, 311, 331
# asyncdb pg: query(sql, *args), queryrow(sql, *args) and execute(sql, *args) all accept bound arguments
```

Routes (`querysource/services.py:364-371`): `/api/v1/datasources`, `/api/v1/datasources/{filter}`,
`/api/v1/datasource` and `/api/v1/datasource/{source}` all map to `DatasourceView`, so all four accept writes.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `allow_groups` | `get_request_session` | awaited call | `querysource/auth/request_gate.py:27` |
| `DatasourceView.put/delete/post` | `allow_groups` | decorator | `datasource.py:444,583,669` |
| `ensure_sql_writable` | `guard_statements` | per script | `guarded_sql.py:61-65` |
| `ensure_table_writable` | destination constructors | call | see above |

### Does NOT Exist (Anti-Hallucination)
- `navigator_auth.decorators.allow_groups`: the library function is `allowed_groups`, and it is unusable here (§2).
- `DatasourceView._enforce_pbac`: the view extends `BaseView`, not `AbstractHandler`.
- `datasource:write`, `datasource:create`, `datasource:manage`: no such actions are in use.
- A `dba` group or policy anywhere in `policies/`.
- Any table-level protection today: `sql_guard` (Rust) classifies statement kinds, not target tables. It is not changed, so no extension rebuild is needed.
- `Table` or `TableOutput` in `WRITE_DESTINATIONS`: only `TableDelete` and `ExecuteSQL` are there.
- A `wiki/` directory: documentation goes to `policies/HARDENING.md` and `CHANGES.rst`.

### Edit Sites (Blueprint Anchors)

Verified against: `c1303dd9`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/auth/group_gate.py` | CREATE | — | — | — |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `from ...auth import ResourceType` | `datasource.py:29` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `    async def put(self):` | `datasource.py:444` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `    async def delete(self):` | `datasource.py:583` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `    async def post(self):` | `datasource.py:669` | 1 |
| `policies/defaults.yaml` | MODIFY | `    enforcing: true` (last line, append after) | `defaults.yaml:37` | 1 |
| `policies/HARDENING.md` | MODIFY | `El listado de gestión es **todo-o-nada**` (line prefix) | `HARDENING.md:46` | 1 |
| `CHANGES.rst` | MODIFY | `Unreleased` | `CHANGES.rst:1` | 1 |
| `querysource/interfaces/guarded_sql.py` | MODIFY | `statements.extend(sql_guard(script))` | `guarded_sql.py:63` | 1 |
| `querysource/providers/sql.py` | MODIFY | `async def query(self):` | `sql.py:246` | 1 |
| `querysource/providers/db.py` | MODIFY | `async def query(self):` | `db.py:23` | 1 |
| `querysource/providers/default.py` | MODIFY | `async def query(self):` | `default.py:117` | 1 |
| `querysource/queries/executor.py` | MODIFY | `driver = 'default'` | `executor.py:121` | 1 |
| `querysource/queries/obj.py` | MODIFY | `elif self._type == 'query':` then `async with` | `obj.py:241` | 1 |
| `querysource/queries/multi/destinations/table.py` | MODIFY | `self._create: bool = bool(kwargs.get("create", False))` | `table.py:244` | 1 |
| `querysource/queries/multi/destinations/table_delete.py` | MODIFY | `raise OutputError("TableDelete: 'table' is required.", category="data")` | `table_delete.py:102` | 1 |
| `querysource/outputs/tables/TableOutput/table.py` | MODIFY | `setattr(self, k, v)` | `table.py:35` | 1 |
| `querysource/handlers/variables.py` | MODIFY | `async def get_variables(self, program: str = None, module: str = None, variable:str=None):` | `variables.py:23` | 1 |
| `querysource/handlers/variables.py` | MODIFY | `async def get_program_id(self, program):` | `variables.py:40` | 1 |
| `querysource/handlers/variables.py` | MODIFY | `async def update_variables(self, result):` | `variables.py:134` | 1 |
| `querysource/handlers/variables.py` | MODIFY | `async def post(self):` | `variables.py:276` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `def _redact_datasource(record: dict) -> dict:` | `datasource.py:48` | 1 |
| `querysource/datasources/handlers/utils.py` | MODIFY | `"args": params` | `utils.py:83` | 1 |
| `tests/unit/test_datasource_redaction.py` | MODIFY | `def test_redacts_combined_record():` | `test_datasource_redaction.py:188` | 1 |
| `querysource/interfaces/protected_tables.py` | CREATE | — | — | — |
| `tests/test_protected_tables.py` | CREATE | — | — | — |
| `tests/handlers/test_variables_sql.py` | CREATE | — | — | — |
| `tests/auth/test_group_gate.py` | CREATE | — | — | — |
| `tests/datasources/test_datasource_view_write_gate.py` | CREATE | — | — | — |
| `tests/policies/test_default_policies_load.py` | MODIFY | `def test_defaults_admin_policy_grants_management_actions():` | `test_default_policies_load.py:130` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Use `functools.wraps`; `@user_session()` re-wraps the methods after `allow_groups` and stays outermost.
- Normalize groups to lowercase, as `querysource/auth/slug_visibility.py:218-225` does.
- Import `allow_groups` from its module; do not add it to `querysource/auth/__init__.py`.

### Known Risks / Gotchas
- **Custom policy directories.** Deployments with their own policies do not receive the new `dba` policy. With PBAC on,
  their `dba` users stay blocked until it is added.
- **Clients without a user session.** Requests authorized only by IP, host or User-Agent get 401 on writes. Automation
  must use an account in one of the two groups.
- **Redacted values can be written back.** A client that GETs a record and POSTs it whole would store `(hidden)` as the password.
  This already happens with GET today; clients must omit unchanged credentials. Document it in `CHANGES.rst`.
- **Existing pipelines or slugs that maintain this table will stop working.** They must move to the API. Search the stored
  definitions for `datasources` before deploying.
- **Error wrapping.** MultiQuery children may surface the rejection with a different status. The guarantee there is that the
  statement does not run and a WARNING is logged.
- **Existing issue, not fixed here**: `get_datasource` interpolates the name into a SELECT (`querysource/interfaces/connections.py:341`).
  It runs as a prepared statement, so it cannot append a second statement, but it should use a parameter.

### External Dependencies
None new.

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec.
- **Module dependency graph**: M2 → M1 (imports `allow_groups`). M5 → M4 (`ensure_table_writable`). M6 → M4 (`ensure_sql_writable`).
  M7 → M2 (same file). M1, M3 and M4 are independent. `test_dba_with_shipped_policy` needs M2 and M3.
- **Shared files**: `querysource/datasources/handlers/datasource.py` (M2 and M7).
- **Exclusive resources**: none; no Cython or Rust rebuild, lockfile change or migration.
- **Cross-feature dependencies**: none.

---

## Consequences

Decision audit not configured in this repository.

---

## 8. Open Questions

- [x] Which operations are restricted? — *Resolved by Jesus Lara, 2026-12-24*: PUT, POST and DELETE.
- [x] How does the group gate coexist with PBAC? — *Resolved by Jesus Lara, 2026-12-24*: the decorator always applies, the PBAC check stays, and a `dba` policy is added to `policies/defaults.yaml`.
- [x] Should `admin` keep write access? — *Resolved by Jesus Lara, 2026-12-24*: yes; the allowed groups are `superuser`, `admin` and `dba`.
- [x] Do the other write paths need protection? — *Resolved by Jesus Lara, 2026-12-24*: yes (Modules 4, 5 and 6).
- [x] Should credentials in responses be redacted? — *Resolved by Jesus Lara, 2026-12-24*: yes, after verifying the gaps (Module 7).
- [ ] Should raw SQL also be blocked from **reading** `public.datasources`? It returns credentials in clear text, but blocking it could break stored slugs. — *Owner: Jesus Lara (follow-up, not blocking)*

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document for this feature)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none`. The repository has no `wiki/` tree. The documentation is `policies/HARDENING.md` and `CHANGES.rst` (Module 3).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-24 | Jesus Lara | Initial draft |
| 0.2 | 2026-12-24 | Jesus Lara | Approved. `admin` keeps write access; added protected table, variables SQL and redaction modules |
