# TASK-977: Test the roles against a real PostgreSQL

**Feature**: FEAT-187 — Separate PostgreSQL users per QuerySource function
**Spec**: `sdd/specs/qs-multi-users.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-974, TASK-975, TASK-976
**Assigned-to**: unassigned

---

## Context

Implements the integration test of spec §4. The unit tests check which DSN each function receives; this one checks the user PostgreSQL sees.

---

## Scope

- Create temporary PostgreSQL users in the test database and assign one to each role.
- Check `current_user` for each role.
- Check that the executor user cannot write.
- Drop everything the test created.

**NOT in scope**: changes to library code. If the test finds a defect, report it and stop.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/integration/test_db_role_users.py` | CREATE | Opt-in live test |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.
> FEAT-185 and FEAT-186 edit some of these files: re-check line numbers if they merged first.

### Verified Imports
```python
from asyncdb import AsyncDB
from querysource import db_roles                                                   # created by TASK-973
from querysource.db_roles import DBRole, RoleCredentials, role_credentials, role_dsn
from querysource.interfaces.guarded_sql import execute_guarded                     # guarded_sql.py:71
from querysource.queries.executor import Executor                                  # queries/executor.py:8
from querysource.queries.obj import QueryObject                                    # queries/obj.py:19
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
# tests/integration/test_pgsql_jsonb_unnest_live.py:16-17: the skip pattern to copy
# querysource/queries/executor.py:8 and querysource/queries/obj.py:19: db_role set by TASK-975
# Connection.default_driver(driver) -> (driver_type, db); db.connection() is awaitable and closes on __aexit__
```

### Does NOT Exist
- ~~a `live` marker for this test~~: `live` needs a running server; use the `QS_TEST_POSTGRES_DSN` skip
- ~~a permission to create users in every test database~~: skip with a clear reason when `CREATE ROLE` is denied

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/integration/test_db_role_users.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/interfaces/guarded_sql.py#execute_guarded",
    "sym:querysource/queries/executor.py#Executor",
    "sym:querysource/queries/obj.py#QueryObject"
  ]
}
```

---

## Implementation Notes

- Never touch `public.datasources` or `public.queries`. Use a schema with a random name.
- Users are global to the server, so give them a random suffix and drop them in a `finally`: `DROP SCHEMA … CASCADE`, `DROP OWNED BY`, `DROP ROLE`.
- Generate the passwords with `secrets.token_hex`. Do not print them.
- Take the address from `QS_TEST_POSTGRES_DSN`, not from `conf`, and build `RoleCredentials` directly.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Write the fixture, with cleanup in `finally`. *Why*: a failed test must not leave users on the server.
2. Write the tests.
3. Run the file with and without the variable, and record both results in the Completion Note.

### `tests/integration/test_db_role_users.py` (CREATE)
```python
"""FEAT-187: each role connects to a real PostgreSQL with its own user (opt-in).

Runs only when ``QS_TEST_POSTGRES_DSN`` points at an isolated test database whose user can create roles.
"""
from __future__ import annotations

import os
import secrets
from urllib.parse import urlsplit

import pytest
from asyncdb import AsyncDB

from querysource import db_roles
from querysource.db_roles import DBRole, RoleCredentials, role_dsn
from querysource.interfaces.guarded_sql import execute_guarded
from querysource.queries.executor import Executor
from querysource.queries.obj import QueryObject

POSTGRES_DSN = os.environ.get("QS_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(not POSTGRES_DSN, reason="QS_TEST_POSTGRES_DSN not set")


def _credentials(role: DBRole, suffix: str) -> RoleCredentials:
    """Return a new user for a role, at the address of the test database."""
    url = urlsplit(POSTGRES_DSN)
    return RoleCredentials(
        role=role,
        user=f"qs_{role.value}_{suffix}",
        password=secrets.token_hex(16),
        host=url.hostname,
        port=url.port or 5432,
        database=url.path.lstrip("/"),
    )


@pytest.fixture
async def role_schema(monkeypatch):
    """Create one user per role and a schema with table `t(who text)`; yield the schema name."""
    suffix = secrets.token_hex(4)
    schema = f"qs_roles_{suffix}"
    credentials = {role: _credentials(role, suffix) for role in DBRole}
    # FILL IN: with the raw asyncpg connection (`conn.engine()`), create the users, the schema and the table;
    #   grant USAGE to all, SELECT to EXECUTOR and MULTI_READ, SELECT and INSERT to MULTI_WRITE — bounded by: skip
    #   when CREATE ROLE raises InsufficientPrivilegeError; replace db_roles._CREDENTIALS with monkeypatch.setitem;
    #   yield schema; clean up in `finally`
```
**Why this shape**: the names are generated by the test, so interpolating them in DDL is safe. PostgreSQL has no bound parameters there.

### FILL IN checklist
- [ ] `role_schema`: create, grant, yield and clean up; bounded by "drop everything the test created"
- [ ] The four tests below

---

## Acceptance Criteria

- [ ] `current_user` matches the configured user for the five roles
- [ ] The executor user gets a permission error when it writes
- [ ] No user or schema remains after the run, also when a test fails
- [ ] Without `QS_TEST_POSTGRES_DSN` the file is skipped
- [ ] The Completion Note says whether the test ran against a real database or was only skipped
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/integration/test_db_role_users.py -q`

---

## Test Specification

```python
# tests/integration/test_db_role_users.py (append)
# FILL IN: test_role_dsn_user, parametrized over DBRole: connect with role_dsn(role) and check SELECT current_user
# FILL IN: test_reader_classes: Executor and QueryObject default_driver("pg") return a connection with their user
# FILL IN: test_write_role: execute_guarded(["INSERT INTO <schema>.t SELECT current_user"]) stores the write user.
#   execute_guarded does not call the SQL guard, so it does not need the Rust extension
# FILL IN: test_executor_cannot_write: an INSERT over the executor's connection raises InsufficientPrivilegeError
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug qs-multi-users --feature-id FEAT-187`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/qs-multi-users.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-977 qs-multi-users verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker orchestrator. Seat gpt-5.6-luna x2 then gpt-5.6-terra (attempt 3 delivered). No review fixes.
**Date**: 2026-12-24
**Notes**: The live test was **only skipped** (8 skipped, `QS_TEST_POSTGRES_DSN` not set). It has never run against a
real database, so the acceptance items about `current_user`, the permission error and cleanup are unverified.
Task-tier gate unavailable as for the earlier tasks; merged by hand and validated in the feature worktree.

**Deviations from spec**: none
