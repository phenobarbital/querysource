# TASK-976: Use the MultiQuery write user

**Feature**: FEAT-187 — Separate PostgreSQL users per QuerySource function
**Spec**: `sdd/specs/qs-multi-users.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-973
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 4. `ExecuteSQL`, hooks, `TableDelete`, `Table` and `TableOutput` write through three places, which all use `DB*` today.

---

## Scope

- Use the write DSN in `execute_guarded` and `TableDeleteDestination._delete_keys`.
- Use the write URLs in `PgOutput`.
- Update the two assertions that name `default_dsn`, and add tests.

**NOT in scope**: PBAC grants on `pg_admin`; MySQL, BigQuery and other outputs; the legacy `querysource/handlers/outputs/tableOutput/postgres.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/interfaces/guarded_sql.py` | MODIFY | Write DSN |
| `querysource/queries/multi/destinations/table_delete.py` | MODIFY | Write DSN |
| `querysource/outputs/tables/TableOutput/postgres.py` | MODIFY | Write URLs |
| `tests/test_guarded_sql.py` | MODIFY | Assertion and test |
| `tests/test_destination_table_delete.py` | MODIFY | Assertion and test |
| `tests/test_table_output_postgres.py` | MODIFY | Test |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.
> FEAT-185 and FEAT-186 edit some of these files: re-check line numbers if they merged first.

### Verified Imports
```python
from querysource.db_roles import DBRole, role_credentials, role_dsn   # created by TASK-973
from querysource.outputs.tables.TableOutput.postgres import PgOutput   # postgres.py:275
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
# querysource/interfaces/guarded_sql.py:71
async def execute_guarded(statements: List[str], *, timeout: float = 3600.0) -> List[str]
# querysource/queries/multi/destinations/table_delete.py:143
async def _delete_keys(self, keys: pd.DataFrame) -> int
# querysource/outputs/tables/TableOutput/postgres.py:283
PgOutput.__init__(self, parent=None, dsn=None, do_update=True, only_update=False, use_async=False, ...)   # ignores dsn
# Table (queries/multi/destinations/table.py:263) and TableOutput (TableOutput/table.py:189) both build PgOutput
```

### Does NOT Exist
- ~~`table_delete.default_dsn`~~ after this task: the import goes away, so tests must not use `td.default_dsn`
- ~~a `role` or `dsn` parameter in `execute_guarded`~~: signatures do not change

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/interfaces/guarded_sql.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/multi/destinations/table_delete.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/outputs/tables/TableOutput/postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_guarded_sql.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_destination_table_delete.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_table_output_postgres.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/interfaces/guarded_sql.py#execute_guarded",
    "sym:querysource/queries/multi/destinations/table_delete.py#TableDeleteDestination._delete_keys",
    "sym:querysource/outputs/tables/TableOutput/postgres.py#PgOutput.__init__"
  ]
}
```

---

## Implementation Notes

- FEAT-185 also edits `guarded_sql.py`, `table_delete.py` and two of these test files. Re-check the anchors if it merged first.
- `PgOutput` keeps ignoring its `dsn` argument, and Flowtask shares it.
- These tests go in the existing files and not in `test_db_role_wiring.py`, so this task can run alongside TASK-974 and TASK-975.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Replace the DSN in the three modules. *Why*: `role_dsn` is called when connecting, not at import, so tests can replace the credentials.
2. Update the docstrings that say `DB*` or `default_dsn`.
3. Update the assertions and add the tests.

### `querysource/interfaces/guarded_sql.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from querysource.conf import default_dsn' <file>)
# REPLACE that import (verified: guarded_sql.py:14)
from querysource.db_roles import DBRole, role_dsn

# occurrences: 1 (verified: grep -cF 'db = AsyncDB("pg", dsn=default_dsn)' <file>)
# REPLACE that line (verified: guarded_sql.py:95)
        db = AsyncDB("pg", dsn=role_dsn(DBRole.MULTI_WRITE))

# REPLACE line 1 of the module docstring, and the first line of the execute_guarded docstring (verified: guarded_sql.py:1,72)
"""Guarded SQL execution on PostgreSQL with the MultiQuery write user, ``DB*`` by default (FEAT-156, FEAT-187).
    """Execute ``statements`` in ONE transaction as the MultiQuery write user and return their status tags.
```

### `querysource/queries/multi/destinations/table_delete.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from querysource.conf import default_dsn' <file>)
# REPLACE that import (verified: table_delete.py:15)
from querysource.db_roles import DBRole, role_dsn

# occurrences: 1 (verified: grep -cF 'db = AsyncDB("pg", dsn=default_dsn)' <file>)
# REPLACE that line (verified: table_delete.py:157)
        db = AsyncDB("pg", dsn=role_dsn(DBRole.MULTI_WRITE))

# REPLACE the last line of the module docstring (verified: table_delete.py:6)
Uses the MultiQuery write user (``DB*`` by default) and runs in a single transaction.
```

### `querysource/outputs/tables/TableOutput/postgres.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ....exceptions import OutputError' <file>)
# BEFORE — insert above that import (verified: postgres.py:35)
from ....db_roles import DBRole, role_credentials

# occurrences: 1 (verified: grep -cF 'dsn = async_default_dsn if use_async else sqlalchemy_url' <file>)
# REPLACE that line (verified: postgres.py:305)
        credentials = role_credentials(DBRole.MULTI_WRITE)
        if credentials is not None:
            dsn = credentials.async_sqlalchemy_url if use_async else credentials.sqlalchemy_url
        else:
            dsn = async_default_dsn if use_async else sqlalchemy_url
```
**Why**: SQLAlchemy needs its own URL scheme, so `PgOutput` cannot use `role_dsn`.

### `tests/test_guarded_sql.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'factory.assert_called_once_with("pg", dsn=default_dsn)' <file>)
# REPLACE that line (verified: test_guarded_sql.py:70); the `default_dsn` import on line 9 stays
    factory.assert_called_once_with("pg", dsn=default_dsn)
# FILL IN: in this test, first set db_roles._CREDENTIALS[DBRole.MULTI_WRITE] to None with monkeypatch — bounded by:
#   the test must not depend on the developer's environment
```

### `tests/test_destination_table_delete.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'patched_db.assert_called_once_with("pg", dsn=td.default_dsn)' <file>)
# REPLACE that line (verified: test_destination_table_delete.py:102)
    patched_db.assert_called_once_with("pg", dsn=role_dsn(DBRole.MULTI_WRITE))
# and import: from querysource.db_roles import DBRole, role_dsn
```

### `tests/test_table_output_postgres.py` (MODIFY)
```python
# FILL IN: append the PgOutput test described in the Test Specification — bounded by spec §4 `test_multi_write_role`
```

### FILL IN checklist
- [ ] `tests/test_guarded_sql.py`: unset the role in the existing test
- [ ] Three new tests; bounded by spec §4 `test_multi_write_role`

---

## Acceptance Criteria

- [ ] With the role unset, the three places use today's DSN or URL
- [ ] With the role set, `execute_guarded`, `TableDelete`, and sync and async `PgOutput` use its user
- [ ] `PgOutput` still ignores its `dsn` argument, and no signature changes
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/test_guarded_sql.py -q`
- `pytest tests/test_source_hooks.py -q`
- `pytest tests/test_destination_table_delete.py -q`
- `pytest tests/test_table_output_postgres.py -q`

---

## Test Specification

```python
from querysource import db_roles
from querysource.db_roles import DBRole


def configure(monkeypatch, role: DBRole, user: str = "role_user") -> db_roles.RoleCredentials:
    """Give a role its own user for one test."""
    credentials = db_roles.build_credentials(role, user, "p@ss/word")
    monkeypatch.setitem(db_roles._CREDENTIALS, role, credentials)
    return credentials

# tests/test_guarded_sql.py (append; uses `configure` above)
async def test_execute_guarded_uses_write_role(fake_db, monkeypatch) -> None:
    factory, _raw, _log = fake_db
    credentials = configure(monkeypatch, DBRole.MULTI_WRITE)
    await execute_guarded(["DELETE FROM t"])
    factory.assert_called_once_with("pg", dsn=credentials.dsn)

# tests/test_destination_table_delete.py (append)
# FILL IN: test_delete_uses_write_role: same check, with patched_db and dest.run()

# tests/test_table_output_postgres.py (append)
# FILL IN: test_pg_output_role, parametrized over use_async and over the role set and unset: patch create_engine and
#   ReflectionHelper in the postgres module, build PgOutput(parent=MagicMock(jsonb_columns=None), dsn="ignored", ...)
#   and check output._dsn. Read postgres.py:307-345 first: with use_async=True it creates another engine or none
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug qs-multi-users --feature-id FEAT-187`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/qs-multi-users.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-976 qs-multi-users verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker orchestrator. Seat gpt-5.6-luna x2 then gpt-5.6-terra (attempt 3 delivered, 42241da7). No review fixes. ruff reports 2 findings in TableOutput/postgres.py (B026, B905) on lines this task did not change.
**Date**: 2026-12-24
**Notes**: The engine reported `validation_failed` ("0 failure(s)") and `coder_merge` then refused with
"attempt ... has no execution_id". The attempt sub-worktrees had no compiled extensions. The branch was reviewed
and merged by hand, then validated in the feature worktree (merge tier). The only remaining failure is
`test_startup_order_before_scheduler`, environmental (`templates/.compiled` in the primary checkout is read-only).

**Deviations from spec**: none
