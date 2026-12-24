# TASK-969: Raw query log helper and its test/queries and multi-query call sites

**Feature**: FEAT-186 — Read-only guard for queries/run and debug log for raw queries
**Spec**: `sdd/specs/log-queries-run.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 4. `POST /api/v2/test/queries` logs the query before the PBAC check and includes condition values. Inline
`/api/v3/queries` children do not log their SQL at all. TASK-971 reuses the helper for `queries/run`.

---

## Scope

- Create `log_raw_query` in `querysource/queries/query_log.py`.
- In `QueryService.run_query`, remove the current log line and call the helper after both PBAC checks.
- In `ThreadQuery.fetch`, call the helper for inline children, before the executor runs.
- Write the tests.

**NOT in scope**: `queries/run` (TASK-971); any statement check on these two endpoints; the existing `_query_preview` logs in `qs.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/query_log.py` | CREATE | `log_raw_query` |
| `querysource/handlers/service.py` | MODIFY | Move and replace the log line in `run_query` |
| `querysource/queries/multi/sources/query.py` | MODIFY | Log inline children in `fetch` |
| `tests/test_query_log.py` | CREATE | Helper tests |
| `tests/test_threadquery_executor.py` | MODIFY | Inline and slug child tests |
| `tests/handlers/test_queryservice_driver_rawquery_pbac.py` | MODIFY | Log after PBAC, no guard |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.handlers.service import QueryService                    # used by the existing PBAC test
from querysource.queries.multi.sources.query import ThreadQuery          # query.py:17
from querysource.queries.multi.sources.executors import RemoteConfig     # executors.py
```

### Existing Signatures to Use
```python
# querysource/handlers/service.py
async def run_query(self, request): ...          # line 53
#   conditions = {**options, **params}           # line 92; `driver` and `query` were already popped from options
#   self.logger.debug(f'Test Query: ...')        # line 93, before the two _enforce_pbac calls (95-106)
#   if query := await self.get_source(           # line 107; rebinds `query`

# querysource/queries/multi/sources/query.py
class ThreadQuery(ThreadSource):                 # line 17
    self._query: dict; self._name: str           # self.logger comes from ThreadSource (sources/base.py:47)
    async def fetch(self): ...                   # line 81
```

### Does NOT Exist
- `ThreadQuery._logger`: threads use `self.logger`, named `querysource.queries.multi.sources.base`.
- A log of inline SQL in `QueryObject`: the `:: Query:` line (`obj.py:214`) only runs for slugs.
- `remote`, `worker` and `tenant` keys in `self._query`: MultiQS pops them before creating the thread.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/queries/query_log.py",
      "action": "CREATE"
    },
    {
      "path": "querysource/handlers/service.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/multi/sources/query.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_query_log.py",
      "action": "CREATE"
    },
    {
      "path": "tests/test_threadquery_executor.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_queryservice_driver_rawquery_pbac.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/service.py#QueryService.run_query",
    "sym:querysource/queries/multi/sources/query.py#ThreadQuery",
    "sym:querysource/queries/multi/sources/query.py#ThreadQuery.fetch"
  ]
}
```

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Create the helper. *Why*: one format for the three entry points.
2. Move the `run_query` log below the PBAC checks. *Why*: a denied request must not log its query.
3. Add the `fetch` call before `execute`. *Why*: it covers local and remote runs, and `QueryObject` later removes keys from the dict.
4. Write the tests.

### `querysource/queries/query_log.py` (CREATE)
```python
"""One log format for ad-hoc queries (FEAT-186)."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any


def log_raw_query(
    logger: logging.Logger,
    origin: str,
    query: Any,
    *,
    driver: str | None = None,
    datasource: str | None = None,
    parameters: Mapping[str, Any] | None = None,
) -> None:
    """Write one DEBUG line describing an ad-hoc query.

    Only parameter names are logged, because values can hold personal data.

    Args:
        logger: Logger of the calling component.
        origin: Entry point label, for example ``queries/run``.
        query: Query text, or the dict used by document databases.
        driver: Driver that runs the query.
        datasource: Datasource name, if any.
        parameters: Query parameters or conditions.
    """
    logger.debug(
        "%s driver=%s datasource=%s parameters=%s query=%r",
        origin,
        driver,
        datasource,
        sorted(str(name) for name in parameters or ()),
        query,
    )
```
**Why this shape**: `%r` escapes line breaks, so a query cannot forge log lines. Import only the standard library: this module is
loaded while `querysource.queries` is still being imported.

### `querysource/handlers/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..outputs import DataOutput' <file>)
# AFTER — insert below `from ..outputs import DataOutput` (verified: service.py:25)
from ..queries.query_log import log_raw_query

# occurrences: 1 (verified: grep -cF "self.logger.debug(f'Test Query: " <file>)
# DELETE that line (verified: service.py:93)

# occurrences: 1 at this indentation (verified: grep -c '^        if query := await self.get_source(' <file>)
# BEFORE — insert above `        if query := await self.get_source(` in run_query (verified: service.py:107)
        log_raw_query(
            self.logger,
            "test/queries",
            query,
            driver=driver,
            datasource=conditions.get("datasource"),
            parameters=conditions,
        )
```

### `querysource/queries/multi/sources/query.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ....interfaces.source_hooks import SourceHooks' <file>)
# AFTER — insert below that import (verified: query.py:9)
from ...query_log import log_raw_query

# occurrences: 1 (verified: grep -cF '        execute_kwargs = {' <file>)
# BEFORE — insert above `        execute_kwargs = {` (verified: query.py:97)
        if "query" in self._query and "slug" not in self._query:
            log_raw_query(
                self.logger,
                f"multiquery:{self._name}",
                self._query["query"],
                driver=self._query.get("driver"),
                datasource=self._query.get("datasource"),
                parameters={k: v for k, v in self._query.items() if k not in ("query", "driver", "datasource")},
            )
```
**Why**: a child with a `slug` runs a stored definition, which is out of scope.

### FILL IN checklist
- [ ] Test bodies in the three test files; bounded by the Test Specification

---

## Acceptance Criteria

- [ ] A permitted `/api/v2/test/queries` call logs exactly one `test/queries` DEBUG line, without condition values.
- [ ] A call denied by PBAC does not log its query.
- [ ] `/api/v2/test/queries` still accepts `DROP TABLE t` (no guard here).
- [ ] An inline child logs one `multiquery:<name>` line with both the local and the remote executor; a slug child logs none.
- [ ] `fetch` passes the same dict to the executor, unchanged.
- [ ] `ruff check` reports no new findings in the changed files.

---

## Validation Commands

- `pytest tests/test_query_log.py -q`
- `pytest tests/test_threadquery_executor.py -q`
- `pytest tests/handlers/test_queryservice_driver_rawquery_pbac.py -q`

---

## Test Specification

```python
# tests/test_query_log.py
import logging

from querysource.queries.query_log import log_raw_query


def test_log_raw_query_format(caplog):
    logger = logging.getLogger("tests.query_log")
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        log_raw_query(logger, "queries/run", "SELECT 1\nFROM t", driver="pg", parameters={"b": "s3cret", "a": 1})
    (record,) = [r for r in caplog.records if r.name == logger.name]
    assert record.levelno == logging.DEBUG
    assert record.getMessage() == (
        "queries/run driver=pg datasource=None parameters=['a', 'b'] query='SELECT 1\\nFROM t'"
    )


def test_log_raw_query_without_parameters(caplog):
    # FILL IN: parameters=None logs [] — bounded by the format above
    ...
```

- `tests/test_threadquery_executor.py`: `test_thread_query_logs_inline`, parametrized with and without
  `RemoteConfig(host="h", port=1)`. Replace `tq._executor` with `AsyncMock()`, as `test_fetch_delegates_to_executor` does, and
  capture the logger `querysource.queries.multi.sources.base`. Add the slug case.
- `tests/handlers/test_queryservice_driver_rawquery_pbac.py`: `test_test_queries_logs_after_pbac` and
  `test_test_queries_not_guarded`, with the existing `env` fixture and `_h("sqler")` / `_h("nobody")`. Capture the logger `QS.Handler`.

---

## Agent Instructions

1. **Work in the feature worktree**: `parrot sdd worktree ensure --slug log-queries-run --feature-id FEAT-186`.
2. **Read the spec** (`sdd/specs/log-queries-run.spec.md`) and check that every `Depends-on` task is `"done"` in `sdd/tasks/index/log-queries-run.json`.
3. **Verify the Codebase Contract** before writing code. FEAT-185 (TASK-962, TASK-965) edits some of the same files, so line
   numbers may have moved: attach to the anchor text, not to the number.
4. **Update the index** to `"in-progress"` with `started_at`, and commit only that file.
5. **Implement** from the blueprint, complete every `FILL IN`, and run the Validation Commands and `ruff check`.
6. **Commit the code**, staging only the files listed in this task.
7. **Close** with `parrot sdd task close TASK-969 log-queries-run verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-coder native seat sonnet, reviewed by sdd-worker
**Date**: 2026-12-24
**Notes**: Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 443s · Tokens: n/a.
No review corrections. Merge-tier validation: 21 passed. The coder could not commit from its sandbox
(read-only sub-worktree git metadata); `coder_merge` committed the delivery.

**Deviations from spec**: none
