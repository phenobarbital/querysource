# TASK-975: Use the executor and MultiQuery read users

**Feature**: FEAT-187 — Separate PostgreSQL users per QuerySource function
**Spec**: `sdd/specs/qs-multi-users.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-973, TASK-974
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 3. `Executor` and `QueryObject` declare their role, and `Connection` uses it for default PostgreSQL connections.

---

## Scope

- Add `db_role` to `Connection` and use it in `__init__`, `default_driver` and the semantic branch of `get_provider`.
- Set `db_role` on `Executor` and `QueryObject`.
- Make `semanticProvider` keep a connection it receives.
- Extend `tests/interfaces/test_db_role_wiring.py`.

**NOT in scope**: single queries through `QS`, `pg_admin` and named datasources, which keep their user; making the per-user credentials of FEAT-091 effective.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/interfaces/connections.py` | MODIFY | `db_role` and its three uses |
| `querysource/queries/executor.py` | MODIFY | `db_role = DBRole.EXECUTOR` |
| `querysource/queries/obj.py` | MODIFY | `db_role = DBRole.MULTI_READ` |
| `querysource/providers/semantic.py` | MODIFY | Keep a received connection |
| `tests/interfaces/test_db_role_wiring.py` | MODIFY | Tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.
> FEAT-185 and FEAT-186 edit some of these files: re-check line numbers if they merged first.

### Verified Imports
```python
from querysource.db_roles import DBRole, role_credentials, role_dsn   # created by TASK-973
from querysource.queries.executor import Executor                      # queries/executor.py:8
from querysource.queries.obj import QueryObject                        # queries/obj.py:19
from querysource.providers.semantic import semanticProvider            # providers/semantic.py:27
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
# querysource/interfaces/connections.py (line numbers before TASK-974)
class Connection:                                                                  # line 47
    def __init__(self, loop=None, **kwargs)                                        # line 66; self._dsn at 83
    def default_connection(self, driver='pg', dsn=None, params=None)               # line 139
    async def default_driver(self, driver, session=None, app=None) -> Any          # line 200; (driver_type, db)
    async def get_provider(self, entry, session=None, app=None)                    # line 274; [conn, provider class]
# querysource/interfaces/queries.py:92: AbstractQuery calls Connection.__init__(self, loop=..., **kwargs)
# querysource/providers/abstract.py:74: BaseProvider.__init__ sets self._connection = connection
# querysource/providers/semantic.py:69: async def _resolve_datasource(self) -> tuple[str, str]
# asyncdb: self._dsn = dsn or self.create_dsn(params), so params alone never change the user
```

### Does NOT Exist
- ~~`Connection.db_role`~~: this task creates it
- ~~`SUPPORTED['postgres']`~~, ~~`SUPPORTED['sa']`~~, ~~`SUPPORTED['cockroachdb']`~~: only `pg` and `pg_admin` reach PostgreSQL in `default_driver`
- ~~`querysource/remote.py`~~: remote children run `QueryObject` inside qworker, so they need no change here

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/interfaces/connections.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/executor.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/obj.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/semantic.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/interfaces/test_db_role_wiring.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/interfaces/connections.py#Connection",
    "sym:querysource/interfaces/connections.py#Connection.default_driver",
    "sym:querysource/interfaces/connections.py#Connection.get_provider",
    "sym:querysource/queries/executor.py#Executor",
    "sym:querysource/queries/obj.py#QueryObject",
    "sym:querysource/providers/semantic.py#semanticProvider._resolve_datasource"
  ]
}
```

---

## Implementation Notes

- An explicit `dsn` argument wins, even when it is `None`, as today.
- `db_role` stays `None` on `Connection`, `QueryConnection` and `QS`. They must not change.
- A configured role replaces the FEAT-091 params, which have no effect on `pg` today.
- A datasource named by the semantic model still wins over the received connection.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add `db_role` and use it in `Connection`.
2. Declare the role in both classes. *Why*: qworker builds `QueryObject` too, so remote children are covered.
3. Change `semanticProvider`.
4. Add the tests.

### `querysource/interfaces/connections.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from typing import TYPE_CHECKING, Any, Optional, Union' <file>)
# REPLACE that import (verified: interfaces/connections.py:9)
from typing import TYPE_CHECKING, Any, ClassVar, Optional, Union

# occurrences: 1 once TASK-974 is merged, which adds this line
# REPLACE `from ..db_roles import DBRole, role_dsn`
from ..db_roles import DBRole, role_credentials, role_dsn

# occurrences: 1 (verified: grep -cF 'pgargs: dict = {' <file>)
# BEFORE — insert above that line, inside class Connection (verified: interfaces/connections.py:51)
    # Role whose PostgreSQL user the default connections use (FEAT-187); None keeps PG_*.
    db_role: ClassVar[Optional[DBRole]] = None

# occurrences: 1 (verified: grep -cF "self._dsn: str = kwargs.get('dsn', asyncpg_url)" <file>)
# REPLACE that line (verified: interfaces/connections.py:83)
        default_dsn = asyncpg_url if self.db_role is None else role_dsn(self.db_role)
        self._dsn: str = kwargs.get('dsn', default_dsn)

# occurrences: 1 (verified: grep -cF "if driver_type == 'asyncdb':" <file>)
# AFTER — insert below that line and its `try:` (verified: interfaces/connections.py:251-252)
                # FEAT-187: asyncdb ignores params when it has a DSN, so the role must set the DSN.
                if driver == 'pg' and self.db_role is not None:
                    credentials = role_credentials(self.db_role)
                    if credentials is not None:
                        return driver_type, AsyncDB(
                            default.driver,
                            dsn=credentials.dsn,
                            params=credentials.params()
                        )

# occurrences: 1 (verified: grep -cF "_provider = self.load_provider('semantic')" <file>)
# REPLACE the `return [None, _provider]` right below that line (verified: interfaces/connections.py:297-298)
            conn = None
            if self.db_role is not None:
                # Used only when the model names no datasource.
                conn = self.default_connection(driver=self._default_driver, dsn=self._dsn)
            return [conn, _provider]
```
**Why**: `return [None, _provider]` appears twice in the method. Change only the one in the `semantic` branch.

### `querysource/queries/executor.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..exceptions import QueryError, QueryException' <file>)
# BEFORE — insert above that import (verified: executor.py:3)
from ..db_roles import DBRole

# occurrences: 1 (verified: grep -cF 'class Executor(BaseQuery):' <file>)
# AFTER — insert below the class docstring (verified: executor.py:8-13)
    db_role = DBRole.EXECUTOR

```

### `querysource/queries/obj.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..exceptions import (' <file>)
# BEFORE — insert above that import (verified: obj.py:6)
from ..db_roles import DBRole

# occurrences: 1 (verified: grep -cF 'class QueryObject(BaseQuery):' <file>)
# AFTER — insert below the class docstring (verified: obj.py:19-24)
    db_role = DBRole.MULTI_READ

```

### `querysource/providers/semantic.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'self._connection = manager.default_connection(driver=driver, dsn=manager.default_dsn)' <file>)
# REPLACE that line (verified: semantic.py:86)
        if self._connection is None:
            self._connection = manager.default_connection(driver=driver, dsn=manager.default_dsn)
```
**Why**: `QS` still passes `None`, so single semantic queries keep today's connection.

### FILL IN checklist
- [ ] Tests in `tests/interfaces/test_db_role_wiring.py`; bounded by the spec §4 rows for M3

---

## Acceptance Criteria

- [ ] `query`, `dry_run` and `introspect` with `driver: pg` use the executor DSN when it is set
- [ ] Slug (`db`), raw (`pg`) and semantic MultiQuery children use the MultiQuery read DSN when it is set
- [ ] With no role set, both classes use `asyncpg_url`
- [ ] `pg_admin`, named datasources, an explicit `dsn` and `QS` are not affected
- [ ] `tests/semantic/test_wiring.py` has no failures beyond the two that `dev` already has (`test_provider_receives_principal`, `test_provider_semantic_error_surfaces_with_code`)
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/interfaces/test_db_role_wiring.py -q`
- `pytest tests/datasources/test_driver_factory_session.py -q`
- `pytest tests/datasources/test_pg_params_for.py -q`
- `pytest tests/test_multiqs_source_hooks.py -q`

---

## Test Specification

Reuse `configure`, `unset_roles` and `fake_db` from TASK-974. Patch `querysource.interfaces.connections.AsyncDB` and read the `dsn` it receives.
```python
# tests/interfaces/test_db_role_wiring.py (append)
# FILL IN: test_executor_role: query, dry_run and introspect with {"query": "SELECT 1", "driver": "pg"}; set and unset.
#   Check Executor's constructor and start() in queries/base.py and queries/executor.py before building it
# FILL IN: test_multi_read_role: QueryObject.default_driver("pg"); get_provider for provider "db";
#   get_provider for "semantic", then semanticProvider._resolve_datasource keeps that connection
# FILL IN: test_role_scope: with both roles set, default_driver("pg_admin") keeps its own DSN; a named datasource
#   (an entry in DATASOURCES) keeps its own; Connection(dsn="postgres://x") keeps it;
#   QS.db_role is None and its semantic branch returns None
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug qs-multi-users --feature-id FEAT-187`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/qs-multi-users.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-975 qs-multi-users verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker orchestrator. Seat gpt-5.6-terra x2 then gpt-5.6-luna (attempt 3 delivered). Review fix
36b6d159 (a test constructed `QS()` with no arguments).
**Date**: 2026-12-24
**Notes**: Task-tier gate unavailable as for TASK-974/976; merged by hand and validated in the feature worktree.
Only remaining failure: `test_startup_order_before_scheduler` (read-only `templates/.compiled`).

**Deviations from spec**: none
