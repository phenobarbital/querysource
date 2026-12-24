# TASK-965: Block protected-table writes in queries and slugs

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-963
**Assigned-to**: unassigned

---

## Context

Implements the call sites of spec §3 Module 4. Raw queries and stored slugs run their SQL as given. When the resolved credentials
can write, any of these paths can insert into `public.datasources`.

**Addition to the spec's file list**: `QueryService.test_slug` runs `EXPLAIN ANALYZE {sql}` (`service.py:772`). In PostgreSQL that
**executes** the statement, so testing a slug that contains an INSERT performs it. The spec requires slugs to reject these writes
(§5), so this path is included here.

---

## Scope

- Call `ensure_sql_writable` before connecting in `sqlProvider`, `dbProvider`, `defaultProvider`, `Executor` and `QueryObject`.
- Call it in `QueryService.test_slug` before `EXPLAIN ANALYZE`, and answer 403.
- Add `test_query_paths_reject` and `test_test_slug_rejects` to `tests/test_protected_tables.py`.

**NOT in scope**: providers for other engines (BigQuery, MySQL, SQL Server...), which cannot reach this table; how `QS` and MultiQuery wrap
provider errors (spec §7 accepts a different status there); `columns()`, which only prepares the statement.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/providers/sql.py` | MODIFY | Check in `query` |
| `querysource/providers/db.py` | MODIFY | Check in `query` |
| `querysource/providers/default.py` | MODIFY | Check in `query` |
| `querysource/queries/executor.py` | MODIFY | Check in `query` |
| `querysource/queries/obj.py` | MODIFY | Check in the raw-query branch |
| `querysource/handlers/service.py` | MODIFY | Check before `EXPLAIN ANALYZE` |
| `tests/test_protected_tables.py` | MODIFY | Call-site tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.interfaces.protected_tables import ProtectedTableError, ensure_sql_writable   # created by TASK-963
from querysource.providers.sql import sqlProvider            # sql.py:27
from querysource.providers.db import dbProvider              # db.py:21
from querysource.providers.default import defaultProvider    # default.py:24
from querysource.queries.executor import Executor            # executor.py:8
from querysource.queries.obj import QueryObject              # obj.py:19
```

### Existing Signatures to Use
```python
# providers: the SQL is self._query; each query() runs `error = None`, then try: async with await self._connection.connection()
sqlProvider.query       # sql.py:246
dbProvider.query        # db.py:23
defaultProvider.query   # default.py:117
# queries
Executor.query          # executor.py:113; SQL is self._query.query, which may be a dict (MongoDB)
QueryObject.query       # obj.py:204; raw branch at 241; SQL is self._qs.query
# querysource/handlers/service.py:690
async def test_slug(self, request): ...   # dry_run at 767, EXPLAIN ANALYZE at 772, except UserFilterDenied at 801
```

### Does NOT Exist
- ~~a check in `BaseProvider.query`~~: it is abstract, and each provider overrides it
- ~~`self._qs.query` as SQL in the slug branch of `QueryObject`~~: there `_qs` is a provider and `query` is its method
- ~~`EXPLAIN` without `ANALYZE` in `test_slug`~~: the statement really runs

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/providers/sql.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/db.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/default.py",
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
      "path": "querysource/handlers/service.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_protected_tables.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/providers/sql.py#sqlProvider.query",
    "sym:querysource/providers/db.py#dbProvider.query",
    "sym:querysource/providers/default.py#defaultProvider.query",
    "sym:querysource/queries/executor.py#Executor.query",
    "sym:querysource/queries/obj.py#QueryObject.query",
    "sym:querysource/handlers/service.py#QueryService.test_slug"
  ]
}
```

---

## Implementation Notes

- Place each call **outside** the following `try`: those blocks end in `except Exception` and would turn the 403 into a generic error.
- `ensure_sql_writable` ignores non-str values, so MongoDB dict queries need no special case.
- `bigqueryProvider` overrides `query`; `scylladbProvider` inherits it and gets the check, which is harmless.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add the import to each module, next to the anchor given. *Why*: it keeps the import blocks minimal.
2. Insert the call at each site. *Why*: every site has its own connection, so there is no single choke point.
3. Add the 403 branch to `test_slug`. *Why*: without it, `except Exception` answers a 500.
4. Write the tests.

### `querysource/providers/sql.py`, `db.py`, `default.py` (MODIFY)
```python
# imports — insert below the anchor line, 1 occurrence each (verified with grep -cF):
#   sql.py:15      `from ..exceptions import DataNotFound, ParserError, QueryException, UserFilterDenied`
#   db.py:17       `from ..types.validators import is_empty`  -> insert ABOVE it
#   default.py:16  `from ..exceptions import QueryException, ParserError`
from ..interfaces.protected_tables import ensure_sql_writable

# occurrences: 1 per file (verified: grep -cF 'error = None' <file>)
# AFTER — insert below `        error = None` in query() (verified: sql.py:249, db.py:26, default.py:120)
        ensure_sql_writable(self._query, source=self.__class__.__name__)
```
**Why**: the line sits between `error = None` and `try`, so the exception leaves the provider unchanged.

### `querysource/queries/executor.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..datasources.introspection import get_introspector' <file>)
# AFTER — insert below that import (verified: executor.py:4)
from ..interfaces.protected_tables import ensure_sql_writable

# occurrences: 1 (verified: grep -cF "driver = 'default'" <file>)
# BEFORE — insert above `        driver = 'default'` (verified: executor.py:121)
        ensure_sql_writable(self._query.query, source="Executor")
```

### `querysource/queries/obj.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..providers import BaseProvider' <file>)
# BEFORE — insert above `from ..providers import BaseProvider` (verified: obj.py:14)
from ..interfaces.protected_tables import ensure_sql_writable

# occurrences: 1 (verified: grep -cF 'async with await self._qs.connection.connection() as conn:' <file>)
# BEFORE — insert above that line, inside `elif self._type == 'query':` (verified: obj.py:242)
            ensure_sql_writable(self._qs.query, source="QueryObject")
```

### `querysource/handlers/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..tenant_errors import TenantError' <file>)
# BEFORE — insert above `from ..tenant_errors import TenantError` (verified: service.py:26)
from ..interfaces.protected_tables import ProtectedTableError, ensure_sql_writable

# occurrences: 1 (verified: grep -cF '# making dry-run to test if query works:' <file>)
# BEFORE — insert above that comment (verified: service.py:770)
            # EXPLAIN ANALYZE executes the statement, so a write would really happen.
            ensure_sql_writable(result, source="test_slug")

# FILL IN: disambiguate — `except UserFilterDenied as err:` appears several times in the file.
#   Use the one inside test_slug (service.py:801), which follows `content_type='text/plain'` / `)` at 798-799.
# BEFORE — insert above it:
        except ProtectedTableError as err:
            raise self.Error(message=str(err), exception=err, code=403) from err
```
**Why**: the check must be outside the inner `try` at line 771, whose `except Exception` would report the rejection as a failed test
with status 200.

### FILL IN checklist
- [ ] `service.py`: locate the `except UserFilterDenied` of `test_slug`; bounded by line 801
- [ ] `tests/test_protected_tables.py`: call-site tests; bounded by spec §4 `test_query_paths_reject`

---

## Acceptance Criteria

- [ ] Each provider, `Executor` and `QueryObject` raise `ProtectedTableError` (403) without opening a connection
- [ ] `test_slug` answers 403 and never runs `EXPLAIN ANALYZE` for such a slug
- [ ] Reads of the table and writes to other tables still reach the connection
- [ ] Each rejection logs one WARNING
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/test_protected_tables.py -q`
- `pytest tests/handlers/test_queryservice_pbac_smoke.py -q`
- `pytest tests/handlers/test_queryexecutor_pbac_smoke.py -q`

---

## Test Specification

```python
# tests/test_protected_tables.py (append)
from unittest.mock import AsyncMock, MagicMock

SQL = "INSERT INTO public.datasources(name) VALUES ('x')"


@pytest.mark.parametrize("path", [
    "querysource.providers.sql:sqlProvider",
    "querysource.providers.db:dbProvider",
    "querysource.providers.default:defaultProvider",
])
async def test_query_paths_reject_providers(path):
    # FILL IN: import the class, build it with cls.__new__(cls), set _query=SQL, _connection=MagicMock(),
    #   _logger=MagicMock(); assert ProtectedTableError with code 403 and _connection.connection not called.
    #   __new__ works on classes whose abstract methods are all implemented; otherwise use a tiny subclass.
    ...


# FILL IN: test_query_paths_reject_executor and _query_object, with the same approach
#   (QueryObject: _type="query", _qs.query=SQL, output_format patched).
# FILL IN: test_test_slug_rejects: patch QueryService.get_source to return an object whose dry_run gives
#   (SQL, None) and whose close is an AsyncMock; assert the provider connection is never used and status 403.
# FILL IN: one control case, "SELECT * FROM public.datasources", that does reach the connection.
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-965 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Seat: gpt-5.6-terra (attempt 3; attempts 1-2 gpt-5.6-luna) · Backend: codex · Duration: 757s total · Tokens: n/a. No review corrections. Sub-worktrees had no compiled extensions, so the task-tier gate failed at collection; merged with git after review, with merge-tier validation green (145 passed) as the gate.

**Deviations from spec**: merged outside coder_merge (gate unavailable: MCP attempt had no execution_id)
