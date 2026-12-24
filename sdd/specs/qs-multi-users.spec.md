---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, postgres, credentials, least-privilege, multiquery]
docs:
  policy: none
---

# Feature Specification: Separate PostgreSQL users per QuerySource function

**Feature ID**: FEAT-187
**Date**: 2026-12-24
**Author**: Jesus Lara
**Status**: approved
**Target version**: 5.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

QuerySource connects to its PostgreSQL database with only two users: a read-write one (`DB*`, which builds
`default_dsn`) and a read-only one (`PG_*`, which builds `asyncpg_url`). Unrelated functions share them:

| Function | User today | Where |
|---|---|---|
| Datasource management (API) | `DB*` | `datasources/handlers/datasource.py:248` |
| Datasource load at startup | `DB*` (master pool) | `connections.py:238` |
| Datasource lookup on a cache miss | `PG_*` | `interfaces/connections.py:339` |
| Query management, describe, definition reads on the HTTP loop | `DB*` (master pool) | `connections.py:227` |
| Query executor (`driver: pg`) | `PG_*` | `queries/executor.py:32,79,127` |
| MultiQuery child queries | `PG_*` | `queries/obj.py:120,187` |
| MultiQuery writes: `TableDelete`, `ExecuteSQL`, hooks, `Table`, `TableOutput` | `DB*` | `guarded_sql.py:95`, `table_delete.py:157`, `TableOutput/postgres.py:305` |

A database administrator therefore cannot limit one function without affecting the others. For example, the user that
writes MultiQuery results can also write `public.datasources`, and the user that runs arbitrary SQL must also be able to
read the credentials stored in that table.

### Goals
- Give each function its own optional PostgreSQL user: datasources, query management, query executor, MultiQuery read and MultiQuery write.
- With no new variable set, every function connects with exactly the DSN it uses today.
- An incomplete user configuration stops startup. It never falls back silently to another user.

### Non-Goals (explicitly out of scope)
- Creating PostgreSQL users or running `GRANT`: the documentation provides the SQL, an administrator runs it.
- A different host, port or database per function. Only the user and password change.
- Single queries and slugs run through `QS` outside MultiQuery. They keep `PG_*`.
- Named datasources and the `pg_admin` driver. They keep their own credentials.
- `VariablesService`, the `querysource` CLI pool, lazy mode and definition reads outside the HTTP loop. They keep today's user.
- The unused legacy `handlers/outputs/tableOutput/postgres.py`.
- PBAC: grants on `pg_admin` for write steps are still required and unchanged.
- Making per-user credentials (FEAT-091) effective (see §7 and §8).

---

## Governing Decisions

Decision audit not configured in this repository.

---

## 2. Architectural Design

### Overview

A new module, `querysource/db_roles.py`, defines five roles and answers one question: which DSN does this role use?

| Role | Variables | When unset |
|---|---|---|
| `DATASOURCES` | `QS_DATASOURCES_USER`, `QS_DATASOURCES_PWD` | `DB*` (lookup on a cache miss: `PG_*`, as today) |
| `MANAGEMENT` | `QS_MANAGEMENT_USER`, `QS_MANAGEMENT_PWD` | `DB*` |
| `EXECUTOR` | `QS_EXECUTOR_USER`, `QS_EXECUTOR_PWD` | `PG_*` |
| `MULTI_READ` | `QS_MULTIQUERY_USER`, `QS_MULTIQUERY_PWD` | `PG_*` |
| `MULTI_WRITE` | `QS_MULTIQUERY_WRITE_USER`, `QS_MULTIQUERY_WRITE_PWD` | `DB*` |

**Fallback.** The original request was to default every role to `DB*`. The executor and MultiQuery reads use `PG_*` today,
so that default would run arbitrary SQL with the read-write user. The user confirmed that these two fall back to `PG_*`.

**Address.** Host, port and database come from the family the role falls back to (`DB*` or `PG_*`). This keeps the
tenant registry namespace and the hooks check `_hooks_target_same_database` valid, because both compare only the address.

**Validation.** An empty value counts as unset. Setting only one of the two variables raises `RuntimeError` at import,
as `conf.py` already does for a missing `DBUSER`. The message names the variables and never their values.

**How each role is applied:**

- **Management** is the user of the existing master pool. `QueryManager`, describe and `DefinitionRepository` already
  acquire from it, so their code does not change and no second pool is opened.
- **Datasources** covers the API handler, the load at startup and the lookup on a cache miss. Startup reuses the master
  pool when both DSNs are equal, and otherwise opens one short-lived connection.
- **Executor and MultiQuery read** are declared as a class attribute, `db_role`, on `Executor` and `QueryObject`. Both
  classes inherit from `Connection`, which reads the attribute when it builds a default connection. Remote MultiQuery
  children are covered too, because qworker also runs `QueryObject`.
- **MultiQuery write** replaces the DSN in `execute_guarded` (`ExecuteSQL` and hooks), `TableDelete` and `PgOutput`.

The role must be applied through the DSN: asyncdb uses `dsn or create_dsn(params)`, so `params` are ignored when a DSN is present.

### Component Diagram
```
env QS_*_USER / QS_*_PWD ──→ conf.py ──→ db_roles.py ── role_dsn() / role_credentials()
                                             │
   ┌───────────────┬─────────────────────────┼──────────────────────┬──────────────────────┐
MANAGEMENT      DATASOURCES               EXECUTOR              MULTI_READ             MULTI_WRITE
master pool     DatasourceView            Executor.db_role      QueryObject.db_role    execute_guarded
                startup load              └── Connection ───────┘                      TableDelete
                get_datasource()              (default_driver, _dsn, semantic)         PgOutput
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `querysource.conf` | extends | Ten new values, read with `config.get` |
| `Connection` | extends | `db_role` attribute; optional `dsn` in `get_connection` |
| `QueryConnection` | modifies | DSN of the master pool; datasource load |
| `Executor`, `QueryObject` | modifies | One class attribute each |
| `semanticProvider` | modifies | Uses the connection it receives when the model names no datasource |
| `execute_guarded`, `TableDeleteDestination`, `PgOutput` | modifies | DSN only |

### Data Models
```python
class DBRole(str, Enum):
    DATASOURCES = "datasources"
    MANAGEMENT = "management"
    EXECUTOR = "executor"
    MULTI_READ = "multiquery"
    MULTI_WRITE = "multiquery_write"
```

### New Public Interfaces

`querysource.db_roles`: `DBRole`, `RoleCredentials`, `role_credentials()` and `role_dsn()` (see Module 1).

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Roles and configuration | yes | Names, fallbacks, validation and quoting fixed below | — |
| M2: Management and datasources | no | Contract fixed | Touches pool startup and connection cleanup |
| M3: Executor and MultiQuery read | no | Contract fixed | Shared `Connection` class; needs care with precedence |
| M4: MultiQuery write | yes | Three DSN replacements | — |
| M5: Documentation | yes | Contents listed below | — |

### Module 1: Roles and configuration
- **Path**: `querysource/db_roles.py` (new), `querysource/conf.py` (modify)
- **Responsibility**: Read the variables, validate them and return the DSN of each role.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # querysource/db_roles.py  (new; imports only the stdlib and querysource.conf)
  @dataclass(frozen=True, slots=True)
  class RoleCredentials:
      """Explicitly configured PostgreSQL user of a role."""
      role: DBRole
      user: str
      password: str = field(repr=False)
      host: str
      port: int | str
      database: str

      @property
      def dsn(self) -> str:
          """asyncpg DSN (postgres://), with user and password percent-encoded."""
      @property
      def sqlalchemy_url(self) -> str:
          """Sync SQLAlchemy URL (postgresql://), percent-encoded."""
      @property
      def async_sqlalchemy_url(self) -> str:
          """Async SQLAlchemy URL (postgresql+asyncpg://), percent-encoded."""
      def params(self) -> dict[str, Any]:
          """Same keys as pgDriver.params(): host, port, username, password, database."""  # verified: pg.py:45

  def build_credentials(role: DBRole, user: str | None, password: str | None) -> RoleCredentials | None:
      """Return the credentials, or None when both values are empty.

      Raises:
          RuntimeError: Only one of user and password is set.
      """

  def role_credentials(role: DBRole) -> RoleCredentials | None:
      """Return the configured credentials of a role, or None when it uses its fallback."""

  def role_dsn(role: DBRole, *, fallback: str | None = None) -> str:
      """Return the role DSN; when unset, `fallback` or the role's default DSN, unmodified."""
  ```
- **Contract**: the unset case returns the existing string from `conf` (`default_dsn` or `asyncpg_url`), not a rebuilt one.
  Dataclass fields without defaults must precede any with defaults; `password` has none. The ten `conf` names equal the variable names.

### Module 2: Management and datasources
- **Path**: `querysource/connections.py`, `querysource/interfaces/connections.py`,
  `querysource/datasources/handlers/datasource.py` (modify)
- **Responsibility**: Use the management user in the master pool and the datasources user for `public.datasources`.
- **Depends on**: Module 1 (`role_dsn`, `DBRole`)
- **Interface Skeleton**:
  ```python
  # querysource/interfaces/connections.py
  def get_connection(self, driver: str = 'pg', evt: asyncio.AbstractEventLoop = None, *,
                     dsn: str | None = None) -> Callable:              # verified: line 109
      """As today; `dsn` replaces asyncpg_url when given."""

  # querysource/connections.py  — the override forwards the new argument
  def get_connection(self, driver: str = 'pg', evt: asyncio.AbstractEventLoop = None, *,
                     dsn: str | None = None) -> AsyncDB: ...           # verified: line 135

  async def _fetch_datasources(self) -> list:                          # new
      """Return the rows of public.datasources, using the datasources user.

      Raises:
          ConfigError: The query failed.
      """
  ```
- **Contract**:
  - The master pool uses `role_dsn(DBRole.MANAGEMENT)`. Lazy mode does not change.
  - `_fetch_datasources` uses the pool when `role_dsn(DATASOURCES) == role_dsn(MANAGEMENT)`. Otherwise it opens one connection
    and closes it, also on error. The row-processing loop in `start` does not change.
  - `get_datasource` connects with `role_dsn(DBRole.DATASOURCES, fallback=asyncpg_url)`.
  - `get_datasource` binds the name: `queryrow("SELECT * FROM public.datasources WHERE name = $1", name)`. Today it interpolates
    a name that can come from a request, and this change can give that query a user with write access.
  - `start` logs one INFO line per role with the role, the user and whether it is configured or uses its fallback. Never a password or DSN.

### Module 3: Executor and MultiQuery read
- **Path**: `querysource/interfaces/connections.py`, `querysource/queries/executor.py`, `querysource/queries/obj.py`,
  `querysource/providers/semantic.py` (modify)
- **Responsibility**: Make default PostgreSQL connections use the role of the class that opens them.
- **Depends on**: Module 1; shares `interfaces/connections.py` with Module 2
- **Interface Skeleton**:
  ```python
  class Connection:                          # verified: interfaces/connections.py:47
      db_role: ClassVar[DBRole | None] = None
  class Executor(BaseQuery):                 # verified: queries/executor.py:8
      db_role = DBRole.EXECUTOR
  class QueryObject(BaseQuery):              # verified: queries/obj.py:19
      db_role = DBRole.MULTI_READ
  ```
- **Contract**:
  - `Connection.__init__`: an explicit `dsn` argument still wins, then `role_dsn(self.db_role)`, then `asyncpg_url`.
    This covers the `db` provider, which already connects with `self._dsn`.
  - `default_driver`: when `driver == 'pg'` and the role is configured, build `AsyncDB` with `credentials.dsn` and
    `credentials.params()`. Every other case, including `pg_admin`, runs today's code.
  - `get_provider`, semantic branch: return a connection on `self._dsn` when `db_role` is set, and `None` otherwise.
  - `semanticProvider._resolve_datasource`: with no `resource.connection`, keep a received connection; otherwise use the
    manager's default, as today. A datasource named by the model still wins.

### Module 4: MultiQuery write
- **Path**: `querysource/interfaces/guarded_sql.py`, `querysource/queries/multi/destinations/table_delete.py`,
  `querysource/outputs/tables/TableOutput/postgres.py` (modify)
- **Responsibility**: Write with the MultiQuery write user.
- **Depends on**: Module 1
- **Contract**: `execute_guarded` and `_delete_keys` use `role_dsn(DBRole.MULTI_WRITE)`. `PgOutput.__init__` uses
  `async_sqlalchemy_url` or `sqlalchemy_url` of the credentials when configured, and today's line otherwise. It keeps
  ignoring its `dsn` argument. Signatures do not change.

### Module 5: Documentation
- **Path**: `docs/DATABASE_USERS.md` (new), `docs/env.example`, `CHANGES.rst` (modify)
- **Responsibility**: Explain the variables and the database permissions each user needs.
- **Depends on**: Modules 2, 3 and 4 (documents their final behavior)
- **Contents**: the role table from §2, the scope limits from §1, the qworker note from §7, a rollout order (create users,
  grant, set variables one role at a time, restart, check the startup log) and example grants:

  | Role | Minimum permissions |
  |---|---|
  | `DATASOURCES` | `SELECT, INSERT, UPDATE, DELETE` on `public.datasources`, plus its sequences if any |
  | `MANAGEMENT` | `SELECT, INSERT, UPDATE, DELETE` on `public.queries` and each tenant `<schema>.queries`; `USAGE` on those schemas |
  | `EXECUTOR`, `MULTI_READ` | `USAGE` and `SELECT` on the data schemas; no access to `public.datasources` |
  | `MULTI_WRITE` | `USAGE` and DML on target schemas, `TEMP` on the database (`TableDelete`), `CREATE` and table ownership where outputs create tables or constraints |

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_unset_roles_keep_current_dsn` | M1 | Every role returns the identical `conf` string: `default_dsn` or `asyncpg_url` |
| `test_configured_role` | M1 | DSN has the new user and the fallback family's address |
| `test_partial_credentials_fail` | M1 | Only user or only password raises `RuntimeError` without the value; empty strings count as unset |
| `test_special_characters` | M1 | A password with `@ / : %` survives parsing of all three URLs |
| `test_repr_hides_password` | M1 | The password is absent from `repr()` |
| `test_pool_uses_management` | M2 | `AsyncPool` receives the management DSN; lazy mode still uses `asyncpg_url` |
| `test_datasource_load_connection` | M2 | Equal DSNs use the pool; different DSNs open one connection, closed also on error |
| `test_get_datasource_role_and_binding` | M2 | Role DSN when set, `asyncpg_url` when not; a quote in the name arrives as a bound argument |
| `test_datasource_view_role` | M2 | `DatasourceView.get_connection` uses the datasources DSN |
| `test_startup_log_has_no_secret` | M2 | One line per role; a marker password does not appear |
| `test_executor_role` | M3 | `query`, `dry_run` and `introspect` with `driver: pg` use the executor DSN |
| `test_multi_read_role` | M3 | Slug (`db`), raw (`pg`) and semantic children use the MultiQuery read DSN |
| `test_role_scope` | M3 | `pg_admin`, named datasources, an explicit `dsn` and plain `QS` are not affected |
| `test_multi_write_role` | M4 | `execute_guarded`, `TableDelete` and sync and async `PgOutput` use the write user |

### Integration Tests

| Test | Description |
|---|---|
| `test_live_role_users` | With `QS_TEST_POSTGRES_DSN` set, create temporary users and check `current_user` for each role and a permission error when the executor writes. Skipped otherwise |

### Validation Contract

tests:
- tests/test_db_roles.py
- tests/interfaces/test_db_role_wiring.py
- tests/interfaces/test_connection_pool_settings.py
- tests/test_guarded_sql.py
- tests/test_source_hooks.py
- tests/test_destination_table_delete.py
- tests/test_table_output_postgres.py
- tests/test_multiqs_source_hooks.py
- tests/datasources/test_driver_factory_session.py
- tests/datasources/test_pg_params_for.py
- tests/datasources/test_datasource_view_pbac.py
- tests/tenants/test_tenant_bootstrap_lookup.py
markers: none

### Test Data / Fixtures

One fixture replaces the credentials that `role_credentials` returns for a role; no test depends on the developer's `.env`.
`QueryConnection` is a singleton, so reuse `_fresh_query_connection_class()` from `test_tenant_bootstrap_lookup.py`.

Two tests in `tests/semantic/test_wiring.py` already fail on `dev` (`test_provider_receives_principal` and
`test_provider_semantic_error_surfaces_with_code`), so that file is not in the contract. This feature must not add failures to it.

---

## 5. Acceptance Criteria

- [ ] With none of the ten variables set, every path in the §1 table uses the same DSN as before.
- [ ] With all five users set, each path connects with its role's user, on the same host, port and database as before.
- [ ] Each role can be configured alone, without affecting the others.
- [ ] Setting only a user or only a password stops startup with a message that names both variables.
- [ ] Neither the executor nor MultiQuery child queries use the `DB*` user unless the request selects `pg_admin`, a datasource that has it, or the operator configures it.
- [ ] `get_datasource` sends the name as a bound argument.
- [ ] No password or DSN appears in logs, error messages or `repr()`.
- [ ] No second connection pool is created.
- [ ] `docs/DATABASE_USERS.md`, `docs/env.example` and `CHANGES.rst` describe the variables, fallbacks and permissions.
- [ ] All tests in the Validation Contract pass, and `ruff check` reports no new findings in the changed files.

---

## 6. Codebase Contract

### Verified Imports
```python
from querysource.conf import default_dsn, asyncpg_url, sqlalchemy_url, async_default_dsn   # conf.py:32,44,34,33
from querysource.conf import DBHOST, DBPORT, DBNAME, PG_HOST, PG_PORT, PG_DATABASE           # conf.py:23-28,38-42
from querysource.connections import QueryConnection                                          # connections.py:38
from querysource.interfaces.connections import Connection, DATASOURCES                       # interfaces/connections.py:47,40
from asyncdb import AsyncDB, AsyncPool                                                       # connections.py:12
```

### Existing Class Signatures
```python
# querysource/interfaces/connections.py
class Connection:                                                                   # line 47
    def __init__(self, loop=None, **kwargs)                                         # line 66; sets self._dsn at 83
    def get_connection(self, driver='pg', evt=None) -> Callable                     # line 109; dsn=asyncpg_url at 123
    def default_connection(self, driver='pg', dsn=None, params=None)                # line 139
    async def default_driver(self, driver, session=None, app=None) -> Any           # line 200; returns (driver_type, db)
    async def get_provider(self, entry, session=None, app=None)                     # line 274; 'db' at 288, 'semantic' at 295
    async def get_datasource(self, name: str)                                       # line 333
    async def datasource(self, name='default', session=None, app=None)              # line 410

# querysource/connections.py
class QueryConnection(Connection, metaclass=Singleton):                             # line 38
    async def definition_connection(self)                                           # line 142; pool on the HTTP loop, else get_connection()
    async def start(self, app=None)                                                 # line 186; pool at 225, datasources at 237-294

# querysource/interfaces/queries.py: AbstractQuery calls Connection.__init__(self, loop=..., **kwargs)   # line 92
# querysource/queries/multi/sources/executors.py:119: LocalExecutor builds QueryObject
# qw/handlers/querysource.py:68,91 (installed qworker): the remote handler builds QueryObject
# querysource/providers/semantic.py:69: semanticProvider._resolve_datasource(self) -> tuple[str, str]
# querysource/interfaces/guarded_sql.py:71: async def execute_guarded(statements, *, timeout=3600.0) -> List[str]
# querysource/queries/multi/destinations/table_delete.py:143: async def _delete_keys(self, keys) -> int
# querysource/outputs/tables/TableOutput/postgres.py:275: class PgOutput(AbstractOutput)
# asyncdb pg: async def queryrow(self, sentence: str, *args)
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `role_dsn(MANAGEMENT)` | `QueryConnection.start` | `AsyncPool(dsn=...)` | `connections.py:227` |
| `role_dsn(DATASOURCES)` | `DatasourceView.get_connection` | `AsyncDB(dsn=...)` | `datasource.py:248` |
| `Connection.db_role` | `default_driver`, `__init__` | class attribute | `interfaces/connections.py:83,251` |
| `role_dsn(MULTI_WRITE)` | `execute_guarded` | `AsyncDB(dsn=...)` | `guarded_sql.py:95` |

### Does NOT Exist (Anti-Hallucination)
- ~~`querysource.db_roles`~~, ~~`DBRole`~~, ~~`role_dsn`~~ and every `QS_*_USER` / `QS_*_PWD` variable above: this feature creates them.
- ~~`SUPPORTED['postgres']`~~, ~~`SUPPORTED['sa']`~~, ~~`SUPPORTED['cockroachdb']`~~: not registered, so `default_driver` rejects them. Only `pg` and `pg_admin` reach PostgreSQL there.
- ~~`querysource/remote.py`~~: `querysource.remote.query_handler` is a name that qworker registers.
- ~~A `wiki/` directory~~: documentation lives in `docs/`.

### Edit Sites (Blueprint Anchors)

Verified against: `57035424`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/db_roles.py` | CREATE | — | — | — |
| `querysource/conf.py` | MODIFY | `SQLALCHEMY_DATABASE_URI = database_url` | `conf.py:47` | 1 |
| `querysource/connections.py` | MODIFY | `dsn=default_dsn,` | `connections.py:227` | 1 |
| `querysource/connections.py` | MODIFY | `async with await self._postgres.acquire() as conn:` | `connections.py:238` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `self._dsn: str = kwargs.get('dsn', asyncpg_url)` | `connections.py:83` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `if driver_type == 'asyncdb':` | `connections.py:251` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `_provider = self.load_provider('semantic')` | `connections.py:297` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `db = self.get_connection(driver='pg')` | `connections.py:339` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `row, error = await conn.queryrow(sql)` | `connections.py:342` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `return AsyncDB('pg', dsn=default_dsn)` | `datasource.py:248` | 1 |
| `querysource/queries/executor.py` | MODIFY | `class Executor(BaseQuery):` | `executor.py:8` | 1 |
| `querysource/queries/obj.py` | MODIFY | `class QueryObject(BaseQuery):` | `obj.py:19` | 1 |
| `querysource/providers/semantic.py` | MODIFY | `self._connection = manager.default_connection(driver=driver, dsn=manager.default_dsn)` | `semantic.py:86` | 1 |
| `querysource/interfaces/guarded_sql.py` | MODIFY | `db = AsyncDB("pg", dsn=default_dsn)` | `guarded_sql.py:95` | 1 |
| `querysource/queries/multi/destinations/table_delete.py` | MODIFY | `db = AsyncDB("pg", dsn=default_dsn)` | `table_delete.py:157` | 1 |
| `querysource/outputs/tables/TableOutput/postgres.py` | MODIFY | `dsn = async_default_dsn if use_async else sqlalchemy_url` | `postgres.py:305` | 1 |
| `tests/test_destination_table_delete.py` | MODIFY | `patched_db.assert_called_once_with("pg", dsn=td.default_dsn)` | `test_destination_table_delete.py:102` | 1 |
| `docs/env.example` | MODIFY | `DBNAME=qs_dev` | `env.example:12` | 1 |
| `docs/DATABASE_USERS.md` | CREATE | — | — | — |
| `tests/test_db_roles.py` | CREATE | — | — | — |
| `tests/interfaces/test_db_role_wiring.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Read configuration with `navconfig` in `conf.py`; type hints and Google-style docstrings; `self.logger`, never `print`.
- Call `role_dsn()` when connecting, not at import, so tests can replace the credentials.

### Known Risks / Gotchas
- **Missing permissions appear only after a role is configured.** Tenant discovery reads `information_schema`, which lists
  only tables the user can access: a management user without rights on a tenant's table makes that tenant disappear
  instead of raising an error. The documentation must say so.
- **The master pool is shared.** Applications that use `app['qs_connection']` directly will also get the management user.
- **`PG_*` still needs `SELECT` on the query tables**, for definition reads in lazy mode and outside the HTTP loop.
- **`PgOutput` is shared with Flowtask.** Setting the MultiQuery write user also changes the user Flowtask writes with, if it loads the same variables.
- **qworker resolves roles from its own environment.** Set the variables there too, or remote children keep `PG_*`.
- **Table ownership.** Outputs that create tables make the write user their owner; later changes by `DB*` may need membership in that role.
- **More connections.** Roles do not add pools, but their short-lived connections count against each user's `CONNECTION LIMIT`.
- **Per-user credentials (FEAT-091) have no effect on `pg` today**, because asyncdb ignores `params` when a DSN is present.
  This feature neither fixes nor worsens that (§8).

### External Dependencies

None.

---

## Worktree Strategy

- **Isolation**: one feature worktree, created from `origin/dev`.
- **Module graph**: M2, M3 and M4 → M1 (they import `role_dsn` or `DBRole`). M5 → M2, M3 and M4 (it documents their behavior).
  M4 can run alongside M2 and M3.
- **Shared files**: `querysource/interfaces/connections.py` (M2 and M3) and `tests/interfaces/test_db_role_wiring.py` (M2, M3 and M4), so those tasks are serialized where they touch them.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: merge FEAT-185 first. It changes `datasource.py`, `guarded_sql.py`, `table_delete.py`,
  `executor.py` and `obj.py`. FEAT-186 also changes the executor. Re-verify the anchors after both merge.

---

## Consequences

Decision audit not configured in this repository.

---

## 8. Open Questions

- [x] What do the executor and MultiQuery reads use when their user is not set? — *Resolved by the user*: `PG_*`, so nothing changes without new configuration. The other roles use `DB*`.
- [x] What does the MultiQuery user cover? — *Resolved by the user*: two users, one for child queries and one for `TableDelete`, `ExecuteSQL`, hooks, `Table` and `TableOutput`.
- [ ] Should single queries through `QS` get their own user later, or keep `PG_*`? — *Owner: Jesus Lara*. Does not block this feature.
- [ ] Should FEAT-091 per-user credentials be fixed for `pg`, and should they then win over the role user? — *Owner: Jesus Lara*. Does not block this feature.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; `reviewer` is `none` in `sdd/config.json`)

---

## 10. Documentation

- **Policy**: `none` (this repository has no `wiki/`; Module 5 delivers the pages in `docs/`)
- **API modules**: `querysource.db_roles`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-24 | Jesus Lara | Initial draft |
