# TASK-996: Enforce grants in definition transactions and reads

**Feature**: FEAT-190 - API-key groups on stored query definitions
**Spec**: `sdd/specs/query-slug-apikey-groups.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (4h)
**Depends-on**: TASK-994
**Assigned-to**: unassigned

---

## Context

Spec §§2–3 M2. A missing row gives no lock. Resolve authorization against the actual winner, keep scheduler audit atomic and expose only literal eligible slugs.

Use decode_attributes, resolve_api_key_groups, read_api_key_groups and strip_api_key_groups from TASK-994 in querysource/api_key_groups.py.

---

## Scope

**Ladder**: M2: repository · R7 · `_write_with_run_as` at `querysource/repositories/definitions.py:643` and PostgreSQL row locks. Does NOT Exist `api_key_slugs` (query: `rg 'def api_key_slugs' querysource/repositories`) · G3–G5, AC5, AC6, AC11–AC14 · Locked comparison, conflict retry, move stripping and grouped read · ~140 LOC (module estimate)

- Extend create, upsert, patch and the transaction helper. Strip grants before projecting a moved row.
- Add the one-query reader and scripted transaction tests using a local fake.

**NOT in scope**: Real two-connection fixtures, handler logic, database migrations and host policies. Call the existing high-impact `_qualified_table` helper unchanged. Its definition and callers outside the listed methods require no edits.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/repositories/definitions.py` | MODIFY | Read, lock, write and strip group grants |
| `tests/tenants/test_api_key_groups_repository.py` | CREATE | Scripted repository regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `e8efb826`. Recheck the named anchors after dependency commits.

### Verified Imports

```python
from collections.abc import Mapping
from querysource.tenants import quote_identifier
from querysource.api_key_groups import (
    decode_attributes, read_api_key_groups, resolve_api_key_groups, strip_api_key_groups,
)
from querysource.tenants import is_configured_default
from typing import Any
from unittest.mock import AsyncMock

import pytest

from querysource.repositories import DefinitionRepository
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity, QueryStore
```

The four grant helpers are supplied by TASK-994. Existing exports are in `querysource/repositories/__init__.py:2`, `querysource/tenant_errors.py:22` and `querysource/tenants.py:29,45,110,431`. Merge imports with the current groups.

### Existing Signatures to Use

- `querysource/repositories/definitions.py:420` · `DefinitionRepository.create` — `async def create(self, store: QueryStore, data: Mapping[str, Any]) -> Mapping[str, Any]:`
- `querysource/repositories/definitions.py:451` · `DefinitionRepository.upsert` — `async def upsert( self, identity: QueryIdentity, data: Mapping[str, Any], *, run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> tuple[Mapping[str, Any], bool]:`
- `querysource/repositories/definitions.py:519` · `DefinitionRepository.patch` — `async def patch( self, identity: QueryIdentity, data: Mapping[str, Any], *, run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> Mapping[str, Any]:`
- `querysource/repositories/definitions.py:643` · `DefinitionRepository._write_with_run_as` — `async def _write_with_run_as( self, store: QueryStore, slug: str, sql: str, values: list, actor: int | None, request_info: Mapping[str, Any] | None, ) -> Mapping[str, Any] | None:`
- `querysource/repositories/definitions.py:865` · `DefinitionRepository.move` — `async def move( self, slug: str, origin: QueryStore, destination: QueryStore, *, actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> None:`
- `querysource/repositories/definitions.py:795` · `DefinitionRepository._project_move` — `def _project_move(row: Mapping[str, Any], origin: QueryStore, dest_columns: frozenset) -> dict:`
- `querysource/repositories/definitions.py:124` · `DefinitionRepository._qualified_table` — `def _qualified_table(self, store: QueryStore) -> str:`
- `querysource/repositories/definitions.py:395` · `DefinitionRepository._validate_write` — `def _validate_write(self, store: QueryStore, data: Mapping[str, Any]) -> tuple[dict, str | None]:`
- `querysource/repositories/definitions.py:691` · `DefinitionRepository._apply_run_as` — `async def _apply_run_as( self, conn: Any, store: QueryStore, slug: str, previous: Any, current: Any, actor: int | None, request_info: Mapping[str, Any] | None, ) -> "RunAsChange | None":`
- `querysource/repositories/definitions.py:358` · `DefinitionRepository.schedulable` — `async def schedulable(self, store: QueryStore) -> tuple[Mapping[str, Any], ...]:`
- `querysource/repositories/definitions.py:611` · `DefinitionRepository._reject_run_as` — `def _reject_run_as(data: Mapping[str, Any]) -> None:`
- `querysource/repositories/definitions.py:165` · `DefinitionRepository._project` — `def _project(self, row: Mapping[str, Any], store: QueryStore) -> dict:`
- `querysource/tenants.py:45` · `QueryIdentity` — `class QueryIdentity:`
- `querysource/tenants.py:29` · `QueryStore` — `class QueryStore:`
- `querysource/tenants.py:110` · `is_configured_default` — `def is_configured_default(store: QueryStore) -> bool:`
- `querysource/tenants.py:431` · `quote_identifier` — `def quote_identifier(value: str) -> str:`
- `querysource/tenant_errors.py:22` · `TenantError` — `class TenantError(QueryException):`
- `querysource/tenant_models.py:24` · `TenantQueryDefinition` — `class TenantQueryDefinition(BaseModel):`
- `tests/tenants/test_run_as_repository_audit.py:43` · `_TxConn.fetch_one` — `async def fetch_one(self, sql, *args, **kwargs):`

### Does NOT Exist

- No existing api_key_slugs method or automatic attributes merge. The old locking SELECT cannot distinguish a missing row by checking attributes alone.
- The model does not enforce grant permissions. Its defaults can introduce attributes and validation filters None.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/repositories/definitions.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/tenants/test_api_key_groups_repository.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/repositories/definitions.py#DefinitionRepository.create",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.upsert",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.patch",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._write_with_run_as",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.move",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._project_move",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._qualified_table",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._validate_write",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._apply_run_as",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.schedulable",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._reject_run_as",
    "sym:querysource/repositories/definitions.py#DefinitionRepository._project",
    "sym:querysource/tenants.py#QueryIdentity",
    "sym:querysource/tenants.py#QueryStore",
    "sym:querysource/tenants.py#is_configured_default",
    "sym:querysource/tenants.py#quote_identifier",
    "sym:querysource/tenant_errors.py#TenantError",
    "sym:querysource/tenant_models.py#TenantQueryDefinition",
    "sym:tests/tenants/test_run_as_repository_audit.py#_TxConn.fetch_one"
  ]
}
```

---

## Implementation Notes

Preserve caller mappings and original bound values. Retain existing program_slug behavior, duplicate key handling, projection, scheduler and transaction rollback. Use the current lowercase `for update` form recognized by the run-as test double. Avoid a second SELECT for grant logging.

Use the installed environment and run tests from the feature checkout with `PYTHONPATH=.` so imports resolve to that checkout. Keep helpers private and use typed signatures and Google-style docstrings.

---

## Implementation Blueprint

### Steps (in order)

1. Bind identity before model construction. Fill an omitted upsert slug and reject conflicts as invalid_tenant before SQL. Decode supplied attributes on copies before validation to avoid JSONB strings.
2. Find the attributes position from the final ordered columns, or the PATCH assignments, so index zero works and omitted PATCH attributes remain untouched. Keep the same columns and parameters for both upsert statements.
3. Lock attributes with jsonb_typeof(attributes) AS attributes_type. Only an object contributes prior grants. Preserve the raw previous value for run-as. Resolve against fresh copies on each attempt to avoid applying a stale decision.
4. On miss, return query_not_found for PATCH with no UPDATE. For upsert validate against empty state, try ON CONFLICT (query_slug) DO NOTHING RETURNING *, TRUE AS is_inserted. On conflict lock once more and recompute from the original request. A vanished winner means tenant_store_unavailable and rollback. Only locked rows take DO UPDATE.
5. Apply run-as once to the successful transactional write. Commit before logging. Strip a moved mark on a row copy before checking compatibility and verify the returned row against that stripped projection.
6. Use _qualified_table and one fetch_all with the §3 predicates. Filter names before parsing marks so each rejected row warns once. Cover all branches using scripted connections.

### `querysource/repositories/definitions.py` (MODIFY)

```python
# occurrences: 1 (grep -Fc "    async def schedulable(" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:358 | `    async def schedulable(self, store: QueryStore) -> tuple[Mapping[str, Any], ...]:`
# occurrences: 1 (grep -Fc "    async def create(" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:420 | `    async def create(self, store: QueryStore, data: Mapping[str, Any]) -> Mapping[str, Any]:`
# occurrences: 1 (grep -Fc "    async def upsert(" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:451 | `    async def upsert(`
# occurrences: 1 (grep -Fc "ON CONFLICT (query_slug) DO UPDATE SET" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:492 | `            ON CONFLICT (query_slug) DO UPDATE SET {', '.join(update_clauses)}`
# occurrences: 1 (grep -Fc "    async def patch(" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:519 | `    async def patch(`
# occurrences: 1 (grep -Fc "    async def _write_with_run_as(" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:643 | `    async def _write_with_run_as(`
# occurrences: 1 (grep -Fc "previous = previous_row.get(\"attributes\") if previous_row else None" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:676 | `                previous = previous_row.get("attributes") if previous_row else None`
# occurrences: 2 (grep -Fc "store, identity.slug, sql, values, run_as_actor, request_info" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:498, 596 | `                store, identity.slug, sql, values, run_as_actor, request_info`
# occurrences: 1 (grep -Fc "projected = self._project_move(raw, origin, dest_columns)" querysource/repositories/definitions.py)
# verified: querysource/repositories/definitions.py:937 | `                    projected = self._project_move(raw, origin, dest_columns)`
from querysource.api_key_groups import (
    decode_attributes, read_api_key_groups, resolve_api_key_groups, strip_api_key_groups,
)
from querysource.tenants import is_configured_default

# querysource/repositories/definitions.py  (modifies)
async def api_key_slugs(self, store: QueryStore) -> dict[str, tuple[str, ...]]:
    """Return {group: sorted slugs} of the store's marked single queries, with one SELECT.

    Exclude provider 'multi'. Warn once per skipped row with a malformed mark or a slug
    containing a pattern character or colon. Never derive a base slug from a format suffix.
    """
    # FILL IN: Single filtered fetch, warn and skip, group sorted tuples (AC6).

async def create(self, store: QueryStore, data: Mapping[str, Any], *, actor: int | None = None,
                 api_key_groups_authorized: bool = False) -> Mapping[str, Any]:
    """Validate against an empty prior state and insert once."""
    # FILL IN: Resolve before INSERT, keep duplicate-key failure (AC1–AC5).

async def upsert(self, identity: QueryIdentity, data: Mapping[str, Any], *,
                 run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None,
                 api_key_groups_authorized: bool = False) -> tuple[Mapping[str, Any], bool]:
    """Atomically write the identity and return its row and creation flag."""
    # FILL IN: Build both statements with identical parameter order (AC11–AC12).

async def patch(self, identity: QueryIdentity, data: Mapping[str, Any], *,
                run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None,
                api_key_groups_authorized: bool = False) -> Mapping[str, Any]:
    """Patch only supplied mutable columns of the locked definition."""
    # FILL IN: Preserve omitted attributes and distinguish an absent target (AC3, AC12).

async def _write_with_run_as(self, store: QueryStore, slug: str, sql: str, values: list,
                             actor: int | None, request_info: Mapping[str, Any] | None, *,
                             insert_if_missing_sql: str | None = None,
                             attributes_index: int | None = None,
                             api_key_groups_authorized: bool = False) -> Mapping[str, Any] | None:
    """Lock and resolve the mark in the run-as transaction. A missing row requires the insert-only
    statement for upsert or raises query_not_found for PATCH. Re-lock on insert conflict."""  # verified: :643
    # FILL IN: Resolve after the lock, retry only a missed upsert and roll back on error.
    # AC8/12: call _apply_run_as once for the winning write before commit.

# Replace both matching call sites. Locate the upsert call after RETURNING *, (xmax = 0) AS is_inserted
# at :497–499 and the PATCH call after values.append(identity.slug) at :595–597.
# row = await self._write_with_run_as(
#     store, identity.slug, sql, values, run_as_actor, request_info
# )
# Pass attributes_index=attributes_index and api_key_groups_authorized=api_key_groups_authorized.
# Only upsert passes insert_if_missing_sql=insert_if_missing_sql.
# Keep ON CONFLICT (query_slug) DO UPDATE SET for a locked row only.
# FILL IN: after _audit_move_run_as, strip the mark before _project_move (AC5).
# Log committed changes with _logger.info and committed move removals with _logger.warning.
```

**Why**: The lock, resolution, physical write and run-as audit must share one transaction. Changing the row copy before projection permits narrow destinations without dropping unrelated data.

### `tests/tenants/test_api_key_groups_repository.py` (CREATE)

```python
"""Test grant persistence through real repository methods and scripted connections."""
from typing import Any
from unittest.mock import AsyncMock

import pytest

from querysource.repositories import DefinitionRepository
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity, QueryStore

def _repository(rows: list[dict[str, Any] | None]) -> tuple[DefinitionRepository, AsyncMock]:
    """Return a repository and a connection with ordered fetch results."""
    # FILL IN: adapt the transaction double from test_run_as_repository_audit.py.
    # Record SQL and arguments and implement async acquisition and fetch_all.

async def test_patch_keeps_mark() -> None:
    """Check a patch of `attributes` without the key keeps the mark."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_upsert_without_attributes_keeps_mark() -> None:
    """Check an upsert that omits `attributes` keeps the mark."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_unauthorized_change_rolls_back() -> None:
    """Check rollback called, no write executed against the locked row, unrelated fields untouched."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_default_is_unauthorized() -> None:
    """Check `create`, `upsert` and `patch` without the argument refuse a new mark."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_upsert_binds_identity() -> None:
    """Check upsert binds identity."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_missing_patch_lock() -> None:
    """Check no row means 404 and no UPDATE, a row with NULL attributes remains editable."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_upsert_conflict_rechecks() -> None:
    """Check upsert conflict rechecks."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_grant_change_logging(caplog: pytest.LogCaptureFixture) -> None:
    """Check one log after commit, none on rollback, no duplicated run-as audit on retry."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_api_key_slugs(caplog: pytest.LogCaptureFixture) -> None:
    """Check grouping, order, one SELECT, exclude multi, warn once per malformed or pattern row."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_api_key_slugs_skips_format_suffixes(caplog: pytest.LogCaptureFixture) -> None:
    """Check api key slugs skips format suffixes."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_move_drops_mark() -> None:
    """Check move drops mark."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.
```

**Why**: A scripted sequence distinguishes no row, a row with SQL NULL, a conflict, and a later locked winner. Use separate cases for failed transactions.

### FILL IN checklist

- [ ] Verify identity, object binding, default-deny, index zero and no-op PATCH (AC1–AC5, AC11).
- [ ] Cover insert-only misses, forbidden retries, lost winners, run-as attribution and commit-sensitive logs (AC8, AC12).
- [ ] Test grouping, warning counts, both move directions and narrow tables (AC5–AC6).

---

## Acceptance Criteria

- [ ] AC1–AC5 — Unauthorized changes roll back the whole request. Reject nonempty marks on other stores, preserve same sets and omission, leave scalar grants invisible. Move strips marks both ways, still rejecting other incompatible data.
- [ ] AC6 — One SELECT uses `attributes->'api_key_groups' IS NOT NULL` and `provider IS DISTINCT FROM 'multi'`. Return sorted tuples per group. Reject any `* ? [ ] :` character without rewriting names. Warn once per invalid row and propagate read failure.
- [ ] AC8, AC11, AC12 — One slug drives lock, SQL and audit. Preserve created flags and program_slug omission. No partial edits, duplicate audit or unbounded retry. Verify 404, 403 and 503 paths.
- [ ] Log a committed change once with store, slug, actor, old and new groups. Warn on move removal after commit. No success logs on rollback or unchanged marks.
- [ ] AC9 — Run `ruff check querysource/repositories/definitions.py tests/tenants/test_api_key_groups_repository.py` and the validation commands below. Record any skips or expected failures.

---

## Validation Commands

- `pytest tests/tenants/test_api_key_groups_repository.py -q`
- `pytest tests/tenants/test_tenant_repository_writes.py tests/tenants/test_run_as_repository_audit.py tests/tenants/test_query_move.py -q`

---

## Test Specification

- `test_patch_keeps_mark` — a patch of `attributes` without the key keeps the mark
- `test_upsert_without_attributes_keeps_mark` — an upsert that omits `attributes` keeps the mark
- `test_unauthorized_change_rolls_back` — rollback called, no write executed against the locked row, unrelated fields untouched
- `test_default_is_unauthorized` — `create`, `upsert` and `patch` without the argument refuse a new mark
- `test_upsert_binds_identity` — omitted slug filled without mutation, mismatch rejected before SQL even for an authorized caller
- `test_missing_patch_lock` — no row means 404 and no UPDATE, a row with NULL attributes remains editable
- `test_upsert_conflict_rechecks` — re-lock the winner, recompute from original input, rollback on forbidden clear or lost winner
- `test_grant_change_logging` — one log after commit, none on rollback, no duplicated run-as audit on retry
- `test_api_key_slugs` — grouping, order, one SELECT, exclude multi, warn once per malformed or pattern row
- `test_api_key_slugs_skips_format_suffixes` — skip `report:csv`, `:csv` and `report:x:y` with one warning each. No derived grant on `report`. A separate `report` row contributes only its own groups
- `test_move_drops_mark` — both directions, mark-only attributes on a narrow destination, other incompatibilities still roll back

Assert ordered SQL, bound mappings, true old and new audit inputs and rollback counts. Include both direct create and ordinary updates. Run the existing move cases against disposable PostgreSQL. Scripted tests alone cannot prove AC12 or AC14.

---

## Agent Instructions

1. Start with `$sdd-start TASK-996` in the main checkout. Work only in the FEAT-190 feature worktree it provisions or reuses.
2. Read the spec, confirm dependencies are done in `sdd/tasks/index/query-slug-apikey-groups.json` and verify the codebase contract. Record the in-progress state through the workflow.
3. Complete the blueprint within the declared files. Resolve all FILL IN items before running validation and committing only scoped changes.
4. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD. Inspect and commit the resulting SDD state.

---

## Completion Note

Pending workflow finalization.
