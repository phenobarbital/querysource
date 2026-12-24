# TASK-978: Document the database users

**Feature**: FEAT-187 — Separate PostgreSQL users per QuerySource function
**Spec**: `sdd/specs/qs-multi-users.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-973, TASK-974, TASK-975, TASK-976
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 5. An administrator needs the variables, the permissions of each user and a safe order to enable them.

---

## Scope

- Create `docs/DATABASE_USERS.md`.
- Add the commented variables to `docs/env.example`.
- Add the change to `CHANGES.rst` under `Unreleased`.

**NOT in scope**: creating users or running `GRANT`; code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `docs/DATABASE_USERS.md` | CREATE | Guide |
| `docs/env.example` | MODIFY | Ten commented variables |
| `CHANGES.rst` | MODIFY | Release note |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.
> FEAT-185 and FEAT-186 edit some of these files: re-check line numbers if they merged first.

### Verified Imports
```python
from querysource.db_roles import DBRole   # created by TASK-973; documented, not modified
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
# Startup log line (TASK-974): "PostgreSQL role <role>: user=<user> (configured|fallback)"
```

### Does NOT Exist
- ~~a `wiki/` directory~~: documentation lives in `docs/`
- ~~variables for a different host, port or database per role~~: only user and password change

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "docs/DATABASE_USERS.md",
      "action": "CREATE"
    },
    {
      "path": "docs/env.example",
      "action": "MODIFY"
    },
    {
      "path": "CHANGES.rst",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Write for a database administrator, in plain English. Take the facts from the code after TASK-974 to TASK-976, not only from the spec.
- Use placeholder passwords only.
- FEAT-185 and FEAT-186 also add text under `Unreleased`. Keep theirs.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Write the guide from the outline below. *Why*: the permissions and warnings come from spec §3 (Module 5) and §7.
2. Add the variables and the release note.
3. Compare every variable name with `querysource/conf.py`.

### `docs/DATABASE_USERS.md` (CREATE)
```markdown
# PostgreSQL users per function

QuerySource can use a different PostgreSQL user for each function. Every user is optional.
Only the user and password change: the host, port and database are those of the fallback.

| Function | Variables | When unset |
|---|---|---|
| Datasource management | `QS_DATASOURCES_USER`, `QS_DATASOURCES_PWD` | `DB*` (lookup of a datasource that is not in memory: `PG_*`) |
| Query management | `QS_MANAGEMENT_USER`, `QS_MANAGEMENT_PWD` | `DB*` |
| Query executor | `QS_EXECUTOR_USER`, `QS_EXECUTOR_PWD` | `PG_*` |
| MultiQuery, read | `QS_MULTIQUERY_USER`, `QS_MULTIQUERY_PWD` | `PG_*` |
| MultiQuery, write | `QS_MULTIQUERY_WRITE_USER`, `QS_MULTIQUERY_WRITE_PWD` | `DB*` |

Set both variables of a function or neither. With only one, QuerySource does not start.

FILL IN: "What each user covers": the paths of the spec §1 table, and what keeps its current user (spec §1, Non-Goals)
FILL IN: "Permissions": the spec §3 Module 5 table as example GRANT statements, one block per user
FILL IN: "Enable the users": create, grant, set one function at a time, restart, check the startup log
FILL IN: "Before you enable them": one short item per risk in spec §7 (tenants that disappear without an error,
  app['qs_connection'], PG_* still reads the query tables, Flowtask, qworker environment, table ownership,
  CONNECTION LIMIT, FEAT-091 credentials)
```

### `docs/env.example` (MODIFY)
```ini
# occurrences: 1 (verified: grep -cF 'DBNAME=qs_dev' docs/env.example)
# AFTER — insert below `DBNAME=qs_dev` (verified: env.example:12)
# Optional PostgreSQL user per function (docs/DATABASE_USERS.md). Set both values or neither.
# QS_DATASOURCES_USER=
# QS_DATASOURCES_PWD=
# QS_MANAGEMENT_USER=
# QS_MANAGEMENT_PWD=
# QS_EXECUTOR_USER=
# QS_EXECUTOR_PWD=
# QS_MULTIQUERY_USER=
# QS_MULTIQUERY_PWD=
# QS_MULTIQUERY_WRITE_USER=
# QS_MULTIQUERY_WRITE_PWD=
```

### `CHANGES.rst` (MODIFY)
```rst
.. occurrences: 1 (verified: grep -cF 'Unreleased' CHANGES.rst)
.. AFTER — insert below the `Unreleased` title and its underline (verified: CHANGES.rst:1-2)

Separate PostgreSQL users per function (FEAT-187)
-------------------------------------------------

- New optional variables ``QS_DATASOURCES_*``, ``QS_MANAGEMENT_*``, ``QS_EXECUTOR_*``,
  ``QS_MULTIQUERY_*`` and ``QS_MULTIQUERY_WRITE_*`` (``_USER`` and ``_PWD``). With none
  set, nothing changes. See ``docs/DATABASE_USERS.md``.
- Setting only one value of a pair stops startup.
- Fixed: the datasource lookup sends the name as a bound parameter.
```
**Why**: the `..` lines are instructions for you. Do not copy them.

### FILL IN checklist
- [ ] Four sections of `DATABASE_USERS.md`; bounded by spec §3 Module 5 and §7

---

## Acceptance Criteria

- [ ] The guide covers variables, fallbacks, scope limits, permissions, rollout order and every risk in spec §7
- [ ] The ten variable names match `querysource/conf.py`
- [ ] `docs/env.example` keeps its variables commented
- [ ] The notes of other features under `Unreleased` are intact
- [ ] The Validation Commands pass

---

## Validation Commands

- `pytest tests/test_db_roles.py -q`

---

## Test Specification

No new tests. The command above confirms that the documented names still load. Check the names with:
```bash
grep -oE "QS_(DATASOURCES|MANAGEMENT|EXECUTOR|MULTIQUERY|MULTIQUERY_WRITE)_(USER|PWD)" docs/DATABASE_USERS.md docs/env.example | sort | uniq -c
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug qs-multi-users --feature-id FEAT-187`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/qs-multi-users.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-978 qs-multi-users verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker orchestrator, in the feature worktree (dba1977f).
**Date**: 2026-12-24
**Notes**: The native sonnet coder delivered nothing: the sandbox hooks denied Bash and writes in its sub-worktree.
The guide is its returned draft, checked against the code where it goes beyond the spec (audit table, CLI pool,
startup datasource load, query table settings). The example GRANT statements were not run against a database.
Not a model defect, so no model feedback was recorded.

**Deviations from spec**: none
