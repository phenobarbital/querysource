# TASK-974: Use the management and datasources users

**Feature**: FEAT-187 — Separate PostgreSQL users per QuerySource function
**Spec**: `sdd/specs/qs-multi-users.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-973
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2. The master pool takes the management user, and everything that reads or writes `public.datasources` takes the datasources user.

---

## Scope

- Build the master pool with the management DSN.
- Load the datasources at startup with the datasources user.
- Use the datasources user in `get_datasource` and `DatasourceView`.
- Bind the name in the `get_datasource` query.
- Log the user of each role at startup.
- Create `tests/interfaces/test_db_role_wiring.py`.

**NOT in scope**: `Connection.db_role`, `default_driver` and the semantic branch (TASK-975); lazy mode and `definition_connection`, which keep `asyncpg_url`; `VariablesService`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/connections.py` | MODIFY | Pool DSN, datasource load, startup log |
| `querysource/interfaces/connections.py` | MODIFY | `dsn` argument, `get_datasource` |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `DatasourceView.get_connection` |
| `tests/interfaces/test_db_role_wiring.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.
> FEAT-185 and FEAT-186 edit some of these files: re-check line numbers if they merged first.

### Verified Imports
```python
from querysource.db_roles import DBRole, role_credentials, role_dsn, role_user   # created by TASK-973
from querysource.connections import QueryConnection                               # connections.py:38
from querysource.interfaces.connections import DATASOURCES, Connection            # interfaces/connections.py:40,47
```

### Existing Signatures to Use
```python
# querysource/db_roles.py (created by TASK-973)
class DBRole(str, Enum): DATASOURCES, MANAGEMENT, EXECUTOR, MULTI_READ, MULTI_WRITE
class RoleCredentials: role, user, password, host, port, database; .dsn, .sqlalchemy_url, .async_sqlalchemy_url, .params()
def role_credentials(role: DBRole) -> RoleCredentials | None        # None when the role uses its fallback
def role_user(role: DBRole) -> str | None
def role_dsn(role: DBRole, *, fallback: str | None = None) -> str
_CREDENTIALS: dict[DBRole, RoleCredentials | None]                  # tests replace entries with monkeypatch.setitem
# querysource/interfaces/connections.py
def get_connection(self, driver: str = 'pg', evt: asyncio.AbstractEventLoop = None) -> Callable   # line 109
async def get_datasource(self, name: str)                                                          # line 333
# querysource/connections.py
def get_connection(self, driver: str = 'pg', evt: asyncio.AbstractEventLoop = None) -> AsyncDB     # line 135
async def start(self, app=None)                                                                    # line 186
# asyncdb pg: async def connection(self) returns the driver; its __aexit__ closes the connection
# asyncdb pg: async def queryrow(self, sentence: str, *args)
# asyncdb pg: async def query(self, sentence, *args, **kwargs) -> (result, error)
```

### Does NOT Exist
- ~~`QueryConnection._fetch_datasources`~~, ~~`QueryConnection._log_db_roles`~~: this task creates them
- ~~a second pool~~: the spec forbids one
- ~~`dsn` in the fake `get_connection` of `tests/tenants/test_tenant_bootstrap_lookup.py:267`~~: it takes only `driver` and `evt`, so `definition_connection` must not pass `dsn`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/connections.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/interfaces/connections.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/datasources/handlers/datasource.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/interfaces/test_db_role_wiring.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/connections.py#QueryConnection.get_connection",
    "sym:querysource/connections.py#QueryConnection.start",
    "sym:querysource/interfaces/connections.py#Connection.get_connection",
    "sym:querysource/interfaces/connections.py#Connection.get_datasource",
    "sym:querysource/datasources/handlers/datasource.py#DatasourceView.get_connection"
  ]
}
```

---

## Implementation Notes

- The lookup on a cache miss uses `PG_*` today, so it passes `fallback=asyncpg_url`. The startup load and the API use the default fallback, `DB*`.
- The rows are already in memory when the connection closes, so the row loop can run after it. Only its indentation changes.
- Never log a DSN or a password, only the role, the user and `configured` or `fallback`.
- TASK-975 edits `interfaces/connections.py` and the new test file after this task.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add the `dsn` argument to both `get_connection` methods. *Why*: the override must accept what the base method accepts.
2. Change `get_datasource` and `DatasourceView.get_connection`.
3. Add `_fetch_datasources` and `_log_db_roles`, then change `start`.
4. Write the tests and run the regression files.

### `querysource/interfaces/connections.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..datasources.drivers import SUPPORTED, BaseDriver' <file>)
# AFTER — insert below that import (verified: interfaces/connections.py:32)
from ..db_roles import DBRole, role_dsn

# occurrences: 1 (verified: grep -cF 'def get_connection(self, driver: str' <file>)
# REPLACE the signature and docstring (verified: interfaces/connections.py:109-111)
    def get_connection(
        self,
        driver: str = 'pg',
        evt: asyncio.AbstractEventLoop = None,
        *,
        dsn: Optional[str] = None,
    ) -> Callable:
        """Useful for internal connections of QS; `dsn` replaces asyncpg_url when given.
        """

# occurrences: 1 (verified: grep -cF 'dsn=asyncpg_url,' <file>)
# REPLACE that line (verified: interfaces/connections.py:123)
            dsn=dsn or asyncpg_url,

# occurrences: 1 (verified: grep -cF "db = self.get_connection(driver='pg')" <file>)
# REPLACE from that line to `row, error = await conn.queryrow(sql)` (verified: interfaces/connections.py:339-342)
        db = self.get_connection(driver='pg', dsn=role_dsn(DBRole.DATASOURCES, fallback=asyncpg_url))
        async with await db.connection() as conn:
            row, error = await conn.queryrow("SELECT * FROM public.datasources WHERE name = $1", name)
```
**Why**: the name can come from a request. Interpolating it was an injection risk, and this query may now run as a user with write access.

### `querysource/datasources/handlers/datasource.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ...conf import default_dsn' <file>)
# REPLACE that import (verified: datasource.py:22); default_dsn has no other use in the file
from ...db_roles import DBRole, role_dsn

# occurrences: 1 (verified: grep -cF "return AsyncDB('pg', dsn=default_dsn)" <file>)
# REPLACE that line (verified: datasource.py:248)
        return AsyncDB('pg', dsn=role_dsn(DBRole.DATASOURCES))
```

### `querysource/connections.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    default_dsn,' <file>)
# DELETE that import line (verified: connections.py:31); asyncpg_url stays, lazy mode uses it

# occurrences: 1 (verified: grep -cF 'from .exceptions import ConfigError' <file>)
# BEFORE — insert above that import (verified: connections.py:33)
from .db_roles import DBRole, role_credentials, role_dsn, role_user

# occurrences: 1 (verified: grep -cF 'def get_connection(self, driver: str' <file>)
# REPLACE the signature (verified: connections.py:135)
    def get_connection(
        self,
        driver: str = 'pg',
        evt: asyncio.AbstractEventLoop = None,
        *,
        dsn: str | None = None,
    ) -> AsyncDB:

# occurrences: 1 (verified: grep -cF 'return super().get_connection(driver=driver, evt=evt)' <file>)
# REPLACE that line (verified: connections.py:140)
        return super().get_connection(driver=driver, evt=evt, dsn=dsn)

# occurrences: 1 (verified: grep -cF 'async def start(self, app' <file>)
# BEFORE — insert above `async def start` (verified: connections.py:186)
    def _log_db_roles(self) -> None:
        """Log the PostgreSQL user of each role, never its password or DSN."""
        for role in DBRole:
            origin = "configured" if role_credentials(role) is not None else "fallback"
            self.logger.info("PostgreSQL role %s: user=%s (%s)", role.value, role_user(role), origin)

    async def _fetch_datasources(self) -> list:
        """Return the rows of public.datasources, using the datasources user.

        Raises:
            ConfigError: The query failed.
        """
        dsn = role_dsn(DBRole.DATASOURCES)
        if dsn == role_dsn(DBRole.MANAGEMENT):
            connection = await self._postgres.acquire()
        else:
            connection = await self.get_connection(driver='pg', evt=self._loop, dsn=dsn).connection()
        async with connection as conn:
            result, error = await conn.query("SELECT * FROM public.datasources;")
            if error:
                raise ConfigError(
                    f'Error on Starting QuerySource: {error!s}'
                )
            return result

# occurrences: 1 (verified: grep -cF 'self._loop = loop' <file>)
# AFTER — insert below that line (verified: connections.py:194)
        self._log_db_roles()

# occurrences: 1 (verified: grep -cF 'dsn=default_dsn,' <file>)
# REPLACE that line (verified: connections.py:227)
                    dsn=role_dsn(DBRole.MANAGEMENT),

# occurrences: 1 (verified: grep -cF 'sql = "SELECT * FROM public.datasources;"' <file>)
# REPLACE from that line to the `raise ConfigError(...)` block (verified: connections.py:237-243)
            result = await self._fetch_datasources()
# FILL IN: dedent the `for row in result:` block (lines 244-294) one level — bounded by: no other change in the loop
```
**Why**: reusing the pool when both DSNs match keeps today's behavior and connection count.

### FILL IN checklist
- [ ] `connections.py::start`: dedent the row loop; bounded by "the row-processing loop does not change"
- [ ] Tests in `tests/interfaces/test_db_role_wiring.py`; bounded by the spec §4 rows for M2

---

## Acceptance Criteria

- [ ] With no role set, the pool, the startup load, the lookup and the view use the same DSN as before
- [ ] Equal DSNs load datasources through the pool; different DSNs open one connection, closed also on error
- [ ] No second pool is created
- [ ] `get_datasource` sends the name as a bound argument
- [ ] The startup log has one INFO line per role and no password
- [ ] Lazy mode and `definition_connection` still use `asyncpg_url`
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/interfaces/test_db_role_wiring.py -q`
- `pytest tests/interfaces/test_connection_pool_settings.py -q`
- `pytest tests/tenants/test_tenant_bootstrap_lookup.py -q`
- `pytest tests/datasources/test_datasource_view_pbac.py -q`

---

## Test Specification

`QueryConnection` is a singleton. Copy `_fresh_query_connection_class()` from `tests/tenants/test_tenant_bootstrap_lookup.py:28`, and patch
`AsyncPool` on the reloaded `querysource.connections` module. Clear the entries you add to `DATASOURCES`.
```python
# tests/interfaces/test_db_role_wiring.py
"""PostgreSQL user of each QuerySource function (FEAT-187)."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from querysource import db_roles
from querysource.db_roles import DBRole


def configure(monkeypatch, role: DBRole, user: str = "role_user") -> db_roles.RoleCredentials:
    """Give a role its own user for one test."""
    credentials = db_roles.build_credentials(role, user, "p@ss/word")
    monkeypatch.setitem(db_roles._CREDENTIALS, role, credentials)
    return credentials


@pytest.fixture(autouse=True)
def unset_roles(monkeypatch):
    """Start with every role unset, whatever the developer's environment has."""
    for role in DBRole:
        monkeypatch.setitem(db_roles._CREDENTIALS, role, None)


def fake_db(**results) -> tuple[MagicMock, MagicMock]:
    """Return (db, conn): `await db.connection()` gives conn, an async context manager."""
    conn = MagicMock(**{name: AsyncMock(return_value=value) for name, value in results.items()})
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(connection=AsyncMock(return_value=conn)), conn

# FILL IN: test_pool_uses_management: AsyncPool gets default_dsn when unset and the role DSN when set;
#   with lazy=True, AsyncDB gets asyncpg_url
# FILL IN: test_datasource_load_connection: equal DSNs acquire from the pool; different DSNs call get_connection once
#   with the datasources DSN; __aexit__ is awaited also when query returns an error (ConfigError)
# FILL IN: test_get_datasource_role_and_binding: role DSN when set, asyncpg_url when not; the name "x' OR 1=1 --"
#   arrives as the second argument of queryrow and is not in the SQL
# FILL IN: test_datasource_view_role: DatasourceView.__new__(DatasourceView).get_connection() with AsyncDB patched
# FILL IN: test_startup_log_has_no_secret: five INFO lines; neither the raw nor the encoded password appears
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug qs-multi-users --feature-id FEAT-187`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/qs-multi-users.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-974 qs-multi-users verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker orchestrator. Seat gpt-5.6-terra x2 then gpt-5.6-luna (attempt 3 delivered, 1ea1c815). Review fixes a7fb7f3a (global module stub in test) and 82360275 (lazy test reused the Singleton). Feedback coder-feedback:d4b39952df939957de282830.
**Date**: 2026-12-24
**Notes**: The engine reported `validation_failed` ("0 failure(s)") and `coder_merge` then refused with
"attempt ... has no execution_id". The attempt sub-worktrees had no compiled extensions. The branch was reviewed
and merged by hand, then validated in the feature worktree (merge tier). The only remaining failure is
`test_startup_order_before_scheduler`, environmental (`templates/.compiled` in the primary checkout is read-only).

**Deviations from spec**: none
