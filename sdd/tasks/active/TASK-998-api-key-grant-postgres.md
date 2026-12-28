# TASK-998: Prove concurrent grant writes and JSONB round trips

**Feature**: FEAT-190 - API-key groups on stored query definitions
**Spec**: `sdd/specs/query-slug-apikey-groups.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-996
**Assigned-to**: unassigned

---

## Context

Spec §4 and AC12/AC14. Scripted SQL cannot prove what happens between a missed lock and a concurrent insert, or what the live asyncdb codec stores.

TASK-996 supplies DefinitionRepository.api_key_slugs, the write keywords and lock retry. Each test uses isolated tables and independent PostgreSQL connections. No shared DDL or conftest edits.

---

## Scope

**Ladder**: M2: repository · R7 · `_write_with_run_as` at `querysource/repositories/definitions.py:643` and PostgreSQL row locks. Does NOT Exist `api_key_slugs` (query: `rg 'def api_key_slugs' querysource/repositories`) · G3–G5, AC5, AC6, AC11–AC14 · Locked comparison, conflict retry, move stripping and grouped read · ~140 LOC (module estimate)

- Create the disposable PostgreSQL integration module for M2 with deterministic two-connection synchronization.
- Exercise the M1 public reader after committed writes and verify physical types, audit rows and final database state.

**NOT in scope**: Changes to production methods, global fixtures, shared schemas, host policy evaluation or package installation.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/tenants/test_api_key_groups_postgres.py` | CREATE | Isolated PostgreSQL race and codec tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `e8efb826`. Recheck the named anchors after dependency commits.

### Verified Imports

```python
import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from collections.abc import AsyncIterator
from asyncdb import AsyncDB

from querysource.api_key_groups import get_api_key_slugs
from querysource.models import QueryModel
from querysource.repositories import DefinitionRepository
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity, TenantRegistry
```

The host adapter comes from M1 through TASK-996's dependency. See `tests/tenants/test_query_move.py:1–128` for AsyncDB, DDL and local cluster patterns. Reuse the approach inside this file. The tenant test directory is not an importable fixture package.

### Existing Signatures to Use

- `tests/tenants/test_query_move.py:77` · `pg_dsn` — `def pg_dsn():`
- `tests/tenants/test_query_move.py:104` · `_factory` — `def _factory(dsn: str):`
- `tests/tenants/test_query_move.py:111` · `_seed` — `async def _seed(dsn: str, rows: dict[str, list[dict[str, Any]]]) -> None:`
- `querysource/tenants.py:171` · `TenantRegistry.discover` — `async def discover( self, conn: pg, *, allowlist: Sequence[str] | None = None, ) -> None:`
- `querysource/tenants.py:394` · `TenantRegistry.resolve` — `def resolve(self, tenant: str | None = None) -> QueryStore:`
- `querysource/tenants.py:45` · `QueryIdentity` — `class QueryIdentity:`
- `querysource/models.py:49` · `QueryModel` — `class QueryModel(Model):`
- `querysource/repositories/definitions.py:113` · `DefinitionRepository.__init__` — `def __init__( self, registry: TenantRegistry, connection_factory: Callable[[], Awaitable[AbstractAsyncContextManager[pg]]], ) -> None:`
- `querysource/repositories/definitions.py:420` · `DefinitionRepository.create` — `async def create(self, store: QueryStore, data: Mapping[str, Any]) -> Mapping[str, Any]:`
- `querysource/repositories/definitions.py:451` · `DefinitionRepository.upsert` — `async def upsert( self, identity: QueryIdentity, data: Mapping[str, Any], *, run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> tuple[Mapping[str, Any], bool]:`
- `querysource/repositories/definitions.py:519` · `DefinitionRepository.patch` — `async def patch( self, identity: QueryIdentity, data: Mapping[str, Any], *, run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> Mapping[str, Any]:`
- `querysource/repositories/definitions.py:643` · `DefinitionRepository._write_with_run_as` — `async def _write_with_run_as( self, store: QueryStore, slug: str, sql: str, values: list, actor: int | None, request_info: Mapping[str, Any] | None, ) -> Mapping[str, Any] | None:`
- `querysource/tenant_errors.py:22` · `TenantError` — `class TenantError(QueryException):`

### Does NOT Exist

- A missing SELECT result supplies no row lock. No test-wide barrier exists in the repository.
- The move fixture is local to its own module and its schema names are reserved for that suite.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/tenants/test_api_key_groups_postgres.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:tests/tenants/test_query_move.py#pg_dsn",
    "sym:tests/tenants/test_query_move.py#_factory",
    "sym:tests/tenants/test_query_move.py#_seed",
    "sym:querysource/tenants.py#TenantRegistry.discover",
    "sym:querysource/tenants.py#TenantRegistry.resolve",
    "sym:querysource/tenants.py#QueryIdentity",
    "sym:querysource/models.py#QueryModel",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.__init__",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.create",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.upsert",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.patch",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._write_with_run_as",
    "sym:querysource/tenant_errors.py#TenantError"
  ]
}
```

---

## Implementation Notes

Use the post-dependency M2 signatures in §3. Use only disposable PostgreSQL with asyncdb. Never reuse the move suite's schema names. Isolate cluster provisioning and cleanup in a synchronous fixture and keep async database operations nonblocking. Restore QueryModel.Meta through monkeypatch.

Use the installed environment and run tests from the feature checkout with `PYTHONPATH=.` so imports resolve to that checkout. Keep helpers private and use typed signatures and Google-style docstrings.

---

## Implementation Blueprint

### Steps (in order)

1. Build a function-scoped unique schema and compatible queries and run-as audit tables so parallel tests do not touch each other. Redirect the configured default and discover it before constructing the repository.
2. Wrap only the first connection's locking fetch_one. After the real SELECT returns None, signal the second writer and pause before returning the result. Use bounded asyncio.Event waits so transaction order is deterministic.
3. Commit a marked row on the second connection, release the first and inspect state from a fresh connection. In finally release events, cancel and await outstanding tasks, close connections and remove only the test schema.
4. Run the mapping and text scenarios independently. Read via SQL and get_api_key_slugs after every commit because a returned Python dict alone cannot prove JSONB object storage.

### `tests/tenants/test_api_key_groups_postgres.py` (CREATE)

```python
"""Verify API-key grant atomicity and the asyncdb JSONB codec on PostgreSQL."""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from collections.abc import AsyncIterator
from asyncdb import AsyncDB

from querysource.api_key_groups import get_api_key_slugs
from querysource.models import QueryModel
from querysource.repositories import DefinitionRepository
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity, TenantRegistry

@pytest.fixture(scope="module")
def pg_dsn() -> Iterator[str]:
    """Yield a disposable DSN and clean up any private cluster started here."""
    # FILL IN: use the §4 disposable fixture pattern, including bounded startup and cleanup.

@pytest.fixture
async def grant_store(pg_dsn: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[dict[str, Any]]:
    """Create an isolated default store, repositories, app mapping and audit table."""
    # FILL IN: construct independent asyncdb connection factories and release resources on failure.

@pytest.mark.parametrize("operation", ["patch", "preserve", "clear"])
async def test_concurrent_marked_insert(grant_store: dict[str, Any], operation: str) -> None:
    """Pause one missed lock, commit the winning insert and verify AC12."""
    missed, resume = asyncio.Event(), asyncio.Event()
    # FILL IN: bound waits and both tasks, verify winner, audits and exact codes after resume.

@pytest.mark.parametrize("as_text", [False, True])
async def test_mark_jsonb_round_trip(grant_store: dict[str, Any], as_text: bool) -> None:
    """Confirm object storage, grouped reads, grant preservation and clearing."""
    # FILL IN: create, upsert, PATCH, omit and clear. Seed a scalar separately for AC14.
```

**Why**: The barrier must wrap a real driver call without substituting synthetic rows. A second connection must commit before the first resumes.

### FILL IN checklist

- [ ] Coordinate each AC12 schedule with explicit signals and a timeout, including teardown on assertion failure.
- [ ] Inspect physical object types and actual grouped results for both input forms. Exclude scalar promotion (AC6, AC14).
- [ ] Include a retry with an attributable scheduler change and inspect the audit table (AC8, AC12).

---

## Acceptance Criteria

- [ ] AC12 — Missed PATCH yields query_not_found (404) without updating the later insert. A losing ordinary upsert returns created=False and preserves the winner's groups. An explicit unauthorized clear returns api_key_groups_forbidden (403) with no partial edit.
- [ ] AC8 — Assert committed scheduler changes result in exactly one run-as audit on retry and no extra audit appears after denial. Use different descriptions and actors so lost writes are visible.
- [ ] AC6, AC14 — Mapping and JSON text persist objects for create, upsert and PATCH. Confirm the one-SELECT host read after each commit, including omitted mark and authorized clear. An existing JSONB string containing object text cannot activate a grant during an unrelated edit.
- [ ] Record an actual PostgreSQL run. A skip or mocked execution does not establish the two-connection or codec criteria.
- [ ] AC9 — Run `ruff check tests/tenants/test_api_key_groups_postgres.py` and the validation commands below. Record any skips or expected failures.

---

## Validation Commands

- `pytest tests/tenants/test_api_key_groups_postgres.py -rs -q`

---

## Test Specification

- `test_concurrent_marked_insert` — two PostgreSQL connections force a missed lock before a marked insert. PATCH returns 404, ordinary upsert preserves the grant, unauthorized clear rolls back with 403
- `test_mark_jsonb_round_trip` — create, upsert and PATCH using object JSON and mappings. Verify JSONB object type, one-SELECT host read, preservation and removal. A pre-existing scalar cannot become a grant on edit

For the race use a default-store winner with a distinct group. For the codec case query jsonb_typeof(attributes) and inspect group membership and sibling keys. Bind object JSON through the public API, seed the scalar explicitly with SQL and compare persisted state before and after an unrelated edit.

---

## Agent Instructions

1. Start with `$sdd-start TASK-998` in the main checkout. Work only in the FEAT-190 feature worktree it provisions or reuses.
2. Read the spec, confirm dependencies are done in `sdd/tasks/index/query-slug-apikey-groups.json` and verify the codebase contract. Record the in-progress state through the workflow.
3. Complete the blueprint within the declared files. Resolve all FILL IN items before running validation and committing only scoped changes.
4. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD. Inspect and commit the resulting SDD state.

---

## Completion Note

Pending workflow finalization.
