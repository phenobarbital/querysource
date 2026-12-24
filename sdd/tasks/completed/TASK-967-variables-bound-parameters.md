# TASK-967: Bind parameters in `VariablesService` SQL

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-963
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 6. `VariablesService` interpolates request values into SQL and runs it with the read-write credentials.
`conn.execute(sql)` without arguments accepts several statements, so a value can append an INSERT into `public.datasources`.

---

## Scope

- Use `$n` parameters in `get_variables`, `get_program_id`, both UPDATEs of `update_variables` and both UPDATEs of `post`.
- Call `ensure_sql_writable` on the stored SQL that `update_variables` runs.
- Create `tests/handlers/test_variables_sql.py`.

**NOT in scope**: authorization for this view; the INSERT in `put`, which already binds parameters; the `self._redis` references (lines 185, 257, 316),
an attribute that is never set: an existing bug to leave alone.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/variables.py` | MODIFY | Bound parameters and stored SQL check |
| `tests/handlers/test_variables_sql.py` | CREATE | Tests with a fake connection |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.handlers.variables import VariablesService                     # variables.py:9
from querysource.interfaces.protected_tables import ensure_sql_writable         # created by TASK-963
```

### Existing Signatures to Use
```python
# querysource/handlers/variables.py
class VariablesService(BaseView):                                               # line 9
    def get_redis(self): ...                                                    # line 10
    def get_db(self): ...                                                       # line 17
    async def get_variables(self, program=None, module=None, variable=None):    # line 23; returns None on any error
    async def get_program_id(self, program):                                    # line 40
    async def update_variables(self, result):                                   # line 134
    async def post(self):                                                       # line 276
# asyncdb pg connection: query(sql, *args), queryrow(sql, *args), execute(sql, *args); each returns (result, error)
```

### Does NOT Exist
- ~~named parameters (`:name`, `%s`)~~: asyncpg uses `$1`, `$2`
- ~~automatic casts~~: asyncpg raises when a str is bound to an integer column
- ~~parameters for identifiers~~: the `SELECT "{field}" FROM {table}` built from stored attributes cannot be bound; it is checked instead

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/variables.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_variables_sql.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/variables.py#VariablesService.get_variables",
    "sym:querysource/handlers/variables.py#VariablesService.get_program_id",
    "sym:querysource/handlers/variables.py#VariablesService.update_variables",
    "sym:querysource/handlers/variables.py#VariablesService.post"
  ]
}
```

---

## Implementation Notes

- Bind `raw_value` as `str(value)`: the interpolated SQL stored the text form of any JSON value.
- Pass `program_id` as it comes from the row. It is already typed by the database.
- Keep the WHERE structure as it is. Today a module or variable without a program gives invalid SQL and so `None`; fixing that would let
  such a request match rows of every program.
- Only the SQL and its arguments change; the Redis calls and the responses stay as they are.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Rewrite the two lookups. *Why*: `put` and `post` depend on them.
2. Rewrite the four UPDATEs. *Why*: they use `execute`, the call that accepts several statements.
3. Add the stored SQL checks before each connection. *Why*: inside the existing `try`, so a rejected variable is skipped like any other failure.
4. Write the tests.

### `querysource/handlers/variables.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..utils.functions import format_date' <file>)
# BEFORE — insert above `from ..utils.functions import format_date` (verified: variables.py:6)
from ..interfaces.protected_tables import ensure_sql_writable

# get_variables — REPLACE lines 25-35 (anchor `async def get_variables(...)`, 1 occurrence, variables.py:23)
        result = None
        args: list = []
        try:
            if program:
                args.append(program)
                sql = f"{sql} WHERE program_slug = ${len(args)}"
            if module:
                args.append(str(module))
                sql = f"{sql} AND module_id::text = ${len(args)}"
            if variable:
                args.append(variable.upper())
                sql = f"{sql} AND variable_name = ${len(args)}"
            db = self.get_db()
            async with await db.connection() as conn:
                result, _ = await conn.query(sql, *args)

# get_program_id — REPLACE line 41, and pass the argument at line 45
# (anchor `async def get_program_id(self, program):`, 1 occurrence, variables.py:40)
        sql = "SELECT program_id FROM troc.troc_programs WHERE program_slug = $1"
                result, _ = await conn.queryrow(sql, str(program))

# update_variables, "table" branch — insert below `logging.debug(sql)` (1 occurrence, variables.py:152)
                        ensure_sql_writable(sql, source="VariablesService")
# and REPLACE lines 160-163
                            sql = (
                                "UPDATE troc.process_variables SET raw_value = $1 "
                                "WHERE program_id = $2 AND variable_name = $3"
                            )
                            ok, _ = await conn.execute(sql, str(value), program, variable)

# update_variables, "sql" branch — insert below `sql = attributes["sql"]` (1 occurrence, variables.py:174)
                        ensure_sql_writable(sql, source="VariablesService")
# and REPLACE lines 182-183
                            up = (
                                "UPDATE troc.process_variables SET raw_value = $1 "
                                "WHERE program_id = $2 AND variable_name = $3"
                            )
                            ok = await conn.execute(up, str(value), program, variable)

# post — REPLACE the SQL at line 311 and at lines 331-333 with the same text
                    sql = (
                        "UPDATE troc.process_variables SET raw_value = $1 "
                        "WHERE program_slug = $2 AND variable_name = $3"
                    )
# FILL IN: pass the arguments at lines 314 and 335. `result, _ = await conn.execute(sql)` occurs twice:
#   line 314 -> (sql, str(value), program, variable); line 335 -> (sql, str(value), program, key)
```
**Why**: `${len(args)}` is an f-string producing `$1`, `$2`...; only the placeholder number is interpolated, never a value.

### FILL IN checklist
- [ ] `post`: arguments of the two `execute` calls; bounded by the current variables of each branch (`variable`, `key`)
- [ ] `tests/handlers/test_variables_sql.py`: test bodies; bounded by spec §4 M6 rows

---

## Acceptance Criteria

- [ ] No SQL string in the file contains a request value
- [ ] An injection payload in program, variable or value reaches the driver only as an argument
- [ ] Stored SQL that writes to `public.datasources` is not run, and logs a WARNING
- [ ] Non-string values are still stored as their text form
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/handlers/test_variables_sql.py -q`

---

## Test Specification

```python
# tests/handlers/test_variables_sql.py
from unittest.mock import AsyncMock, MagicMock

import pytest

from querysource.handlers.variables import VariablesService

PAYLOAD = "x'; INSERT INTO public.datasources(name) VALUES ('evil'); --"


@pytest.fixture
def service(monkeypatch):
    """Return (service, conn) with a fake database connection and Redis."""
    conn = MagicMock()
    conn.query = AsyncMock(return_value=([], None))
    conn.queryrow = AsyncMock(return_value=({"program_id": 1, "value": "2026-01-01"}, None))
    conn.execute = AsyncMock(return_value=("UPDATE 1", None))
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    db = MagicMock(connection=AsyncMock(return_value=conn))
    svc = VariablesService.__new__(VariablesService)
    monkeypatch.setattr(svc, "get_db", lambda: db, raising=False)
    monkeypatch.setattr(svc, "get_redis", MagicMock(), raising=False)
    return svc, conn


async def test_variables_bound_lookup(service):
    svc, conn = service
    await svc.get_variables(PAYLOAD, "7", PAYLOAD)
    sql, *args = conn.query.await_args.args
    assert "evil" not in sql
    assert args == [PAYLOAD, "7", PAYLOAD.upper()]


# FILL IN: test_variables_bound for get_program_id, for update_variables, and for both branches of post
#   (patch get_arguments and json_data; assert on conn.execute.await_args and ignore the later Redis error).
# FILL IN: test_variables_stored_sql: attributes {"sql": "INSERT INTO public.datasources ..."} and
#   {"table": "x; DELETE FROM public.datasources", "column": "c"}; queryrow is not awaited.
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-967 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Implemented by the orchestrator (attempt 2) from the blueprint. The native sonnet attempt delivered nothing: the sandbox hook refused its writes to the pool sub-worktree. Commit 4435b787; merge-tier validation green. post() still returns no response when the single-variable UPDATE path raises (pre-existing).

**Deviations from spec**: none
