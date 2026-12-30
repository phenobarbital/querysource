# TASK-1025: Answer 503 on OData when the definition store is down at read time

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-1024
**Assigned-to**: unassigned
**Discovered-from**: `issue:b43d466668c2`
**Discovered-from**: `issue:32eebd7c0779`

---

## Context

`ODataService._fail` maps a `TenantError` of status 503 to an OData `unavailable` response, but only registry discovery
raises one. `DefinitionRepository.odata_enabled` and `_fetch_row` let driver errors through, so a database that goes
down after startup answers 500 and is recorded as an execution error. The current test calls `_fail` directly, so it
does not show this.

## Scope

- Raise `TenantError(error_code="tenant_store_unavailable")` from `odata_enabled` and `_fetch_row` when the connection
  is refused, lost, timed out or exhausted, or when the store table is missing.
- Test it in the repository and through OData requests.
- **Scope widened by the owner (2026-12-30)**, after the stop recorded in the Completion Note:
  - `Connection.get_query_slug` re-raises a `TenantError` whose `code` is 503, without retrying, instead of
    turning it into `SlugNotFound`. Other codes keep their current behaviour.
  - The multi-query child inspection reports `exists: None` (not `False`) for a 503 `TenantError`, keeps the
    code in `error`, and reports `works: False`.
  - These two call sites are no longer a reason to stop.

**NOT in scope**: the other repository reads and every write path (`_translate_write_error` stays as it is); the
program-predicate query in `querysource/odata/schema.py`; retries; changes in other callers of `get`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/repositories/definitions.py` | MODIFY | translate outages in the two reads |
| `tests/tenants/test_odata_enabled_definitions.py` | MODIFY | repository tests |
| `tests/handlers/test_odata_service.py` | MODIFY | request-level test |
| `querysource/interfaces/connections.py` | MODIFY | let a 503 through `get_query_slug` |
| `querysource/handlers/multi.py` | MODIFY | unknown existence on a 503 child |
| `tests/tenants/test_tenant_bootstrap_lookup.py` | MODIFY | `get_query_slug` test |
| `tests/tenants/test_multi_handler_definition.py` | MODIFY | child inspection test |

## Codebase Contract (Anti-Hallucination)

Verified at `3fdc2dde` (origin/dev), Python 3.11, asyncdb 2.16.6.

### Verified Imports
```python
from contextlib import AbstractAsyncContextManager          # definitions.py; add asynccontextmanager
from collections.abc import Awaitable, Callable, Mapping    # definitions.py; add AsyncIterator
from asyncdb.drivers.pg import UndefinedColumnError, UndefinedTableError, pg    # definitions.py
from asyncdb.exceptions import ConnectionMissing, ConnectionTimeout, TooManyConnections, UninitializedError
import asyncpg      # asyncdb's pg driver is built on it
from querysource.tenant_errors import TenantError           # definitions.py
```

### Existing Signatures to Use
```python
# querysource/repositories/definitions.py — DefinitionRepository
async def _fetch_row(self, store: QueryStore, slug: str) -> Mapping[str, Any] | None      # line 233; used by get and two more
async def odata_enabled(self, store: QueryStore) -> tuple[LoadedDefinition, ...]          # line 360
self.connection_factory      # `async with await self.connection_factory() as conn:`
# asyncdb.drivers.pg wraps every driver error and keeps the original as __cause__:
#   acquire: TooManyConnections | ConnectionTimeout | UninitializedError | ProviderError
#   fetch_one / fetch_all: StatementError (missing table or column) | ProviderError (PostgresError) |
#                          plain Exception("Error on Fetch: ...") for anything else, e.g. OSError or InterfaceError
# asyncpg.PostgresConnectionError covers ConnectionDoesNotExistError.
# asyncpg.exceptions: CannotConnectNowError, AdminShutdownError, CrashShutdownError, TooManyConnectionsError, InterfaceError
```

### Does NOT Exist
- ~~a typed asyncdb error for a connection lost during a fetch~~ — it is a plain `Exception`; inspect `__cause__`.
- ~~`TenantError(code=503)`~~ — the status comes from `error_code` through `OWNERSHIP_STATUS`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/repositories/definitions.py", "action": "MODIFY"},
    {"path": "tests/tenants/test_odata_enabled_definitions.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_service.py", "action": "MODIFY"},
    {"path": "querysource/interfaces/connections.py", "action": "MODIFY"},
    {"path": "querysource/handlers/multi.py", "action": "MODIFY"},
    {"path": "tests/tenants/test_tenant_bootstrap_lookup.py", "action": "MODIFY"},
    {"path": "tests/tenants/test_multi_handler_definition.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/repositories/definitions.py#DefinitionRepository._fetch_row",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.odata_enabled"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Add `_is_store_outage` beside the other module helpers — *why*: the driver hides the useful type in `__cause__`.
2. Add `_reading` and use it in the two reads only — *why*: other reads have callers with their own error handling.
3. Read each caller of `DefinitionRepository.get` and `_fetch_row` — *why*: none may start to treat an outage as
   "query not found" or as permission. If one does, stop and report it; do not edit it here.

### `querysource/repositories/definitions.py` (MODIFY)
```python
_OUTAGE_ERRORS: tuple[type[BaseException], ...] = (
    OSError,  # connection refused or reset, and TimeoutError
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    asyncpg.exceptions.CannotConnectNowError,
    asyncpg.exceptions.AdminShutdownError,
    asyncpg.exceptions.CrashShutdownError,
    asyncpg.exceptions.TooManyConnectionsError,
    UndefinedTableError,
    ConnectionMissing,
    ConnectionTimeout,
    TooManyConnections,
    UninitializedError,
)


def _is_store_outage(err: BaseException | None) -> bool:
    """Return whether an error, or one it was raised from, means the store cannot be read."""
    while err is not None:
        if isinstance(err, _OUTAGE_ERRORS):
            return True
        err = err.__cause__
    return False


    # in DefinitionRepository, above `_fetch_row`
    @asynccontextmanager
    async def _reading(self, store: QueryStore) -> AsyncIterator[pg]:
        """Yield a connection for one read.

        Raises:
            TenantError: ``tenant_store_unavailable`` when the store cannot be read.
        """
        try:
            async with await self.connection_factory() as conn:
                yield conn
        except Exception as err:
            if not _is_store_outage(err):
                raise
            _logger.error("Definition store %s.%s unavailable: %s", store.schema, store.table, type(err).__name__)
            raise TenantError(
                f"Definition store not available: {store.schema}.{store.table}",
                error_code="tenant_store_unavailable",
            ) from err
```
In `_fetch_row` (line 237) and `odata_enabled` (line 369), replace
`async with await self.connection_factory() as conn:` with `async with self._reading(store) as conn:`. That line occurs
14 times in the file: change only these two.

**Why**: keep only the two fetches inside the block, so a validation error on a row is never reported as an outage. A
syntax error, a missing column or a permission error is not an outage and must propagate unchanged. The message must
not contain the driver's text, which can include the DSN. Read the module docstring first: no
`from __future__ import annotations` here.

### `tests/tenants/test_odata_enabled_definitions.py` (MODIFY)
```python
# FILL IN: parametrize over odata_enabled and get.
#   Outages: UninitializedError on acquire; Exception("Error on Fetch") from ConnectionResetError during the fetch;
#   ProviderError from asyncpg ConnectionDoesNotExistError; StatementError from UndefinedTableError.
#   Bounded by: TenantError, error_code "tenant_store_unavailable", code 503, no driver text in the message.
# FILL IN: StatementError from UndefinedColumnError propagates unchanged from both reads.
```

### `tests/handlers/test_odata_service.py` (MODIFY)
```python
@pytest.mark.parametrize("endpoint", ["service_document", "metadata", "entity_set"])
async def test_store_outage_during_a_request_is_503(monkeypatch, endpoint):
    """A store that goes down after startup answers 503 through the real repository."""
    # FILL IN: make `get_definition_repository` return a real DefinitionRepository(registry=env.store,
    # connection_factory=<raises UninitializedError("... password=secret")>) — bounded by: status 503, code
    # `unavailable`, "secret" not in the body, "qs_execution_error" not in request.
```
Keep `test_tenant_store_unavailable_is_503_without_execution_error`.

### `querysource/interfaces/connections.py` (MODIFY)
In `Connection.get_query_slug`, at the start of `except TenantError as ex:` (one occurrence):
```python
                if ex.code == 503:
                    raise  # the store cannot be read: not the same as a missing query
```
Its only in-package caller chain is `get_slug` -> `MultiQS.query`, which already lets a 503 `TenantError` through.

### `querysource/handlers/multi.py` (MODIFY)
In the child inspection, around `await repo.get(identity)` (one occurrence):
```python
            except TenantError as terr:
                # 503: the store could not be read, so existence is unknown.
                exists = None if terr.code == 503 else False
                error = terr.error_code
```
and count an unknown child as not working:
```python
        works = all(
            c['exists'] is not False and c['allowed'] is not False and not c.get('error') for c in children
        )
```
Raw children have no error, so they still count as working.

### Tests for the two call sites
- `test_tenant_bootstrap_lookup.py`: a `get` raising `tenant_store_unavailable` makes `get_query_slug` raise that
  `TenantError` after one call (see `test_lazy_lookup_without_request` for the fakes).
- `test_multi_handler_definition.py`: a child whose `get` raises `tenant_store_unavailable` gives `exists` None,
  `error` `tenant_store_unavailable` and `works` False (see `test_multi_dry_run_missing_child_marks_not_works`).

### FILL IN checklist
- [ ] `get_query_slug` 503 test and child inspection 503 test
- [ ] repository outage matrix and the non-outage case
- [ ] request-level test on the three endpoints

## Acceptance Criteria

- [ ] Service document, `$metadata` and entity set answer 503 `unavailable` when the store connection fails during a request.
- [ ] Errors that are not outages keep their type and still answer 500.
- [ ] No driver text reaches the client, and the outage is not marked as a query execution error.
- [ ] The Completion Note lists the callers of `get` that were read and what they do with a 503 `TenantError`.
- [ ] `get_query_slug` raises the 503 `TenantError`; a missing query is still `SlugNotFound`.
- [ ] The multi-query inspection never reports an unreadable store as a missing query or a working pipeline.
- [ ] `ruff check` passes on every touched Python file.

## Validation Commands

- `pytest tests/tenants/test_odata_enabled_definitions.py -q`
- `pytest tests/handlers/test_odata_service.py -q`
- `pytest tests/tenants/test_tenant_repository_writes.py -q`
- `pytest tests/test_qs_principal.py -q`
- `pytest tests/tenants/test_tenant_bootstrap_lookup.py -q`
- `pytest tests/tenants/test_multi_handler_definition.py -q`

## Completion Note


- Task: TASK-1025
- Feature: querysource-powerbi
- Implementation SHA: 6fdf3ae8fdadcaa46ec16a718b71bbcaafb6325e
- Closed at (UTC): 2026-12-30T01:16:34+00:00
- Fix commits: 6fdf3ae8fdadcaa46ec16a718b71bbcaafb6325e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| callers | get callers read: get_query_slug and multi child inspection now handle 503; qs.py, queries/multi, obj.py, slug_visibility let it propagate; scheduler.py logs store unavailable; manager.py, tenant.py, handlers/scheduler.py raise or report it. |
| merge_check | Per-task merge check skipped with owner approval (2026-12-30). Task tier had 110 passed, 1 failed: test_startup_order_before_scheduler, read-only templates/.compiled in the sandbox. Owner ran that file on the host: 4 passed. Merge tier on the feature branch: 2380 passed, 3 skipped. |
| notes | Black pass NOT performed: black missing (exit 127). ruff check passed. |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 · Duration: 716s · Tokens: n/a |

**Correction after the feature review (2026-12-30).** The callers list above is wrong about the
`auth/slug_visibility.py` loader: its error reaches `handlers/describe.py`, which answers 404 for any `TenantError`,
so a store outage reads as "not found" there (`issue:efa07d442246`). The program-filter query in `odata/schema.py`
also still answers 500 on an outage (`issue:0dd7e1c8be3e`).

**Fixed (2026-12-30, owner approved).** Both gaps are fixed in `14d15fd9`: `handlers/describe.py` answers 503, and the
program filter reads through `DefinitionRepository.program_rows`. These edits go beyond this task's file list. The new
tests failed without the fix (9 failures) and pass with it; merge tier: 2388 passed, 3 skipped. Black pass not
performed (`black` missing).
