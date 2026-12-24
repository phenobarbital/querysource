# TASK-971: Guard and log queries/run in Executor.query

**Feature**: FEAT-186 — Read-only guard for queries/run and debug log for raw queries
**Spec**: `sdd/specs/log-queries-run.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-969, TASK-970
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2. `Executor.query` is reached only from `POST /api/v1/queries/run`, so the guard does not affect other endpoints.

---

## Scope

- In `Executor.query`, run the guard after the datasource or driver is resolved and before a connection is opened.
- Log a WARNING on rejection, without the query text, and the `log_raw_query` DEBUG line when the query will run.
- Take the driver from the datasource when the payload names one.
- Write the HTTP tests.

**NOT in scope**: `dry_run`, `introspect`, the handler, the RethinkDB `eval`, and other endpoints.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/executor.py` | MODIFY | `_guard_query` and its call in `query` |
| `tests/handlers/test_queryexecutor_readonly.py` | CREATE | HTTP tests with a fake connection |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.queries.query_log import log_raw_query          # created by TASK-969
from querysource.queries.readonly import ensure_read_only        # created by TASK-970
from querysource.exceptions import QueryException                # exceptions.py:6; already imported in executor.py:3
from querysource.handlers.executor import QueryExecutor          # handlers/executor.py:20
```

### Existing Signatures to Use
```python
# querysource/queries/executor.py
class Executor(BaseQuery):                       # line 8
    async def query(self): ...                   # line 113
#   driver = 'default'                                      line 121
#   if datasource := self._query.datasource:                line 122
#       _, db = await self.datasource(datasource)           line 123
#   elif driver := self._query.driver: ...                  line 125
#   if db is None: raise QueryError(...)                    lines 133-137
#   try: ... except (RuntimeError, QueryException) → QueryError(code=400)   lines 138-198

self._logger                                     # interfaces/queries.py:79, named "QS.Executor"
async def datasource(self, name, ...)            # interfaces/connections.py:410 → (source, AsyncDB); source.driver is a str
async def default_driver(self, driver, ...)      # interfaces/connections.py:200 → (driver_type, AsyncDB)
# querysource/queries/models.py:11 — Query: driver (default 'pg'), datasource, query (str | dict), parameters (dict)
# querysource/handlers/executor.py:196 — except (QueryError, QueryException): self.error(status=ex.code)
```

### Does NOT Exist
- A connection opened by `datasource()` or `default_driver()`: both only build the `AsyncDB` object. `db.connection()` opens it.
- A reliable `self._query.driver` for datasources: it keeps its default, `'pg'`.
- `Query.slug`: the model is strict and rejects it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/queries/executor.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_queryexecutor_readonly.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/queries/executor.py#Executor",
    "sym:querysource/queries/executor.py#Executor.query"
  ]
}
```

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add the imports.
2. Bind `source` instead of `_`. *Why*: `source.driver` decides the dialect.
3. Call `_guard_query` between the `db is None` check and the `try`. *Why*: inside that `try`, every `QueryException` becomes a 400, so the 403 would be lost.
4. Write the tests.

### `querysource/queries/executor.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from .base import BaseQuery' <file>)
# AFTER — insert below `from .base import BaseQuery` (verified: executor.py:5)
from .query_log import log_raw_query
from .readonly import ensure_read_only

# occurrences: 1 (verified: grep -cF "driver = 'default'" <file>); the `datasource()` line alone occurs twice
# REPLACE these three consecutive lines in query() (verified: executor.py:121-123):
#         driver = 'default'
#         if datasource := self._query.datasource:
#             _, db = await self.datasource(datasource)
# WITH:
        driver = 'default'
        source = None
        if datasource := self._query.datasource:
            source, db = await self.datasource(datasource)

# occurrences: 1 (verified: grep -cF '        if db is None:' <file>)
# AFTER — insert below the `raise QueryError(...)` of `if db is None:`, above `        try:` (verified: executor.py:133-138)
        self._guard_query(source.driver if source is not None else driver)

# BEFORE — insert above `    async def query(self):` (1 occurrence, verified: executor.py:113)
    def _guard_query(self, driver: str) -> None:
        """Reject anything but reads, then log the query that is about to run.

        Args:
            driver: Driver of the resolved connection.

        Raises:
            QueryException: The guard rejected the query (403 or 400).
        """
        try:
            ensure_read_only(self._query.query, driver)
        except QueryException as ex:
            self._logger.warning(
                "queries/run rejected driver=%s datasource=%s reason=%s", driver, self._query.datasource, ex
            )
            raise
        log_raw_query(
            self._logger,
            "queries/run",
            self._query.query,
            driver=driver,
            datasource=self._query.datasource,
            parameters=self._query.parameters,
        )

```
**Why this shape**: do not reassign the local `driver`. The influx, rethink and mongo branches compare it, and with a datasource it must stay
as it is today. The log runs before the mongo branch, which removes keys from the query dict. If TASK-965 has already added
`ensure_sql_writable` above `driver = 'default'`, leave it there: both checks are needed.

### FILL IN checklist
- [ ] `tests/handlers/test_queryexecutor_readonly.py`: remaining test bodies; bounded by the Test Specification

---

## Acceptance Criteria

- [ ] `DROP` and `ALTER` return 403, unparseable SQL returns 400, and `db.connection` is never called in either case.
- [ ] A `SELECT` returns 200, and the text passed to `db.query` is identical to the one received.
- [ ] An executed query logs one `queries/run` DEBUG line with parameter names and no values.
- [ ] A rejected query logs one WARNING without its text and no DEBUG execution line.
- [ ] A `sqlserver` datasource without `driver` in the payload accepts `SELECT TOP 5 * FROM [a].[b]`.
- [ ] Existing PBAC tests pass unchanged.
- [ ] `ruff check` reports no new findings in the changed files.

---

## Validation Commands

- `pytest tests/handlers/test_queryexecutor_readonly.py -q`
- `pytest tests/handlers/test_queryexecutor_pbac_smoke.py -q`
- `pytest tests/integration/test_pbac_enforcement.py -q`

---

## Test Specification

The fixture below was run against the current code when this task was written.

```python
# tests/handlers/test_queryexecutor_readonly.py
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from querysource.handlers.executor import QueryExecutor
from querysource.queries.executor import Executor

URL = "/api/v1/queries/run"


class FakeConn:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def is_connected(self):
        return True

    def output_format(self, frmt):
        return None


@pytest.fixture
def fake_db():
    db = MagicMock()
    db.connection = AsyncMock(return_value=FakeConn())
    db.query = AsyncMock(return_value=([{"a": 1}], None))
    return db


@pytest_asyncio.fixture
async def client(monkeypatch, fake_db):
    source = SimpleNamespace(driver="sqlserver")
    monkeypatch.setattr(Executor, "default_driver", AsyncMock(return_value=("asyncdb", fake_db)))
    monkeypatch.setattr(Executor, "datasource", AsyncMock(return_value=(source, fake_db)))
    app = web.Application()
    app.router.add_post(URL, QueryExecutor().query)
    async with TestClient(TestServer(app)) as test_client:
        yield test_client


@pytest.mark.parametrize("query", ["DROP TABLE t", "ALTER TABLE t ADD c int"])
async def test_run_rejects_drop(client, fake_db, query):
    resp = await client.post(URL, json={"query": query, "driver": "pg"})
    assert resp.status == 403
    fake_db.connection.assert_not_called()


async def test_run_select_logs_debug(client, fake_db, caplog):
    payload = {"query": "SELECT 1", "driver": "pg", "parameters": {"b": "s3cret"}}
    with caplog.at_level(logging.DEBUG, logger="QS.Executor"):
        resp = await client.post(URL, json=payload)
    assert resp.status == 200
    fake_db.query.assert_awaited_once_with("SELECT 1", b="s3cret")
    # FILL IN: exactly one "queries/run driver=" DEBUG record from QS.Executor, containing 'b' and not 's3cret'


# FILL IN: test_run_rejects_unparseable, test_rejection_logs_warning, test_datasource_driver_selects_dialect
#   — bounded by spec §4 "Integration Tests"
```

---

## Agent Instructions

1. **Work in the feature worktree**: `parrot sdd worktree ensure --slug log-queries-run --feature-id FEAT-186`.
2. **Read the spec** (`sdd/specs/log-queries-run.spec.md`) and check that every `Depends-on` task is `"done"` in `sdd/tasks/index/log-queries-run.json`.
3. **Verify the Codebase Contract** before writing code. FEAT-185 (TASK-962, TASK-965) edits some of the same files, so line
   numbers may have moved: attach to the anchor text, not to the number.
4. **Update the index** to `"in-progress"` with `started_at`, and commit only that file.
5. **Implement** from the blueprint, complete every `FILL IN`, and run the Validation Commands and `ruff check`.
6. **Commit the code**, staging only the files listed in this task.
7. **Close** with `parrot sdd task close TASK-971 log-queries-run verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-coder seats gpt-5.6-terra (attempts 1-2) and gpt-5.6-luna (attempt 3, merged), reviewed by sdd-worker
**Date**: 2026-12-24
**Notes**: The engine task gates failed at import (no compiled extensions in attempt sub-worktrees), so the branch was
merged with git and validated afterwards. Review fixes ffff92bd and 3c7e3140 tighten one log assertion.
Feature-tier validation: 135 passed. The engine lint autofix also removed the unused `RqlDriverError` import.

**Deviations from spec**: none
