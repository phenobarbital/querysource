# TASK-997: Protect grants during legacy management writes

**Feature**: FEAT-190 - API-key groups on stored query definitions
**Spec**: `sdd/specs/query-slug-apikey-groups.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-994
**Assigned-to**: unassigned

---

## Context

Spec §3 M3 and AC13. If either store dependency is unavailable, no grant comparison is possible. Avoid both direct attributes writes and stale full-model updates.

TASK-994 adds invalid_api_key_groups to OWNERSHIP_STATUS. This task establishes URL and body slug agreement and owns the legacy branches of QueryManager.patch, put and post.

---

## Scope

**Ladder**: M3: management API · R7 · `enforce_request_pbac` at `querysource/auth/request_gate.py:65` and `tenant_error_response` at `querysource/handlers/query_stores.py:24`. Does NOT Exist `_legacy_update` (query: `rg 'def _legacy_update' querysource/handlers`) · G3, AC4, AC7, AC8, AC11, AC13 · Grant decision, handler wiring and selective legacy writes · ~110 LOC (module estimate)

- Resolve a single slug for both persistence paths. Implement the legacy field-presence guard and _legacy_update.
- Exercise legacy behavior in the existing PBAC suite, including the authorized missing-row regression.

**NOT in scope**: New repository grant keywords, repository error translation, policy changes, GET, DELETE and shared test fixtures.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/manager.py` | MODIFY | Canonical input and safe legacy writes |
| `tests/handlers/test_management_pbac.py` | MODIFY | Seed permitted PATCH and test both legacy outcomes |

---

## Codebase Contract (Anti-Hallucination)

Verified at `e8efb826`. Recheck the named anchors after dependency commits.

### Verified Imports

```python
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from querysource.handlers.query_stores import tenant_error_response
from querysource.models import QueryModel
from querysource.tenant_errors import TenantError
from querysource.tenants import quote_identifier

# Existing management PBAC suite
from typing import Any
import pytest
from aiohttp.test_utils import TestClient
from .conftest import FakeQSConnection
```

Use existing QueryModel (`querysource/models.py:49,123–126`) and TenantError imports. The renderer is at `querysource/handlers/query_stores.py:24` and the identifier helper at `querysource/tenants.py:431`. Keep tests local to the existing suite and use its session middleware.

### Existing Signatures to Use

- `querysource/handlers/manager.py:531` · `QueryManager.patch` — `async def patch(self):`
- `querysource/handlers/manager.py:795` · `QueryManager.put` — `async def put(self):`
- `querysource/handlers/manager.py:911` · `QueryManager.post` — `async def post(self):`
- `querysource/handlers/manager.py:218` · `QueryManager._enforce_definition_access` — `async def _enforce_definition_access(self, slug: str | None, action: str) -> None:`
- `querysource/models.py:49` · `QueryModel` — `class QueryModel(Model):`
- `querysource/tenants.py:431` · `quote_identifier` — `def quote_identifier(value: str) -> str:`
- `querysource/handlers/query_stores.py:24` · `tenant_error_response` — `def tenant_error_response(exc: TenantError) -> web.Response:`
- `querysource/tenant_errors.py:22` · `TenantError` — `class TenantError(QueryException):`
- `tests/handlers/test_management_pbac.py:179` · `test_manager_write_allowed_with_manage` — `async def test_manager_write_allowed_with_manage(pbac_env, method):`
- `tests/handlers/test_management_pbac.py:75` · `pbac_env` — `async def pbac_env(tmp_path):`
- `tests/handlers/test_management_pbac.py:94` · `_h` — `def _h(who: str) -> dict:`
- `tests/handlers/conftest.py:67` · `FakeConn.fetch_one` — `async def fetch_one(self, sql: str, *args: Any) -> dict | None:`
- `tests/handlers/conftest.py:93` · `FakeQSConnection` — `class FakeQSConnection:`

### Does NOT Exist

- There is no column-limited `_legacy_update` today. An ORM instance may hold a stale attributes snapshot.
- The existing pbac_env omits the registry. A repository mock alone cannot select the repository path.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_management_pbac.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/manager.py#QueryManager.patch",
    "sym:querysource/handlers/manager.py#QueryManager.put",
    "sym:querysource/handlers/manager.py#QueryManager.post",
    "sym:querysource/handlers/manager.py#QueryManager._enforce_definition_access",
    "sym:querysource/models.py#QueryModel",
    "sym:querysource/tenants.py#quote_identifier",
    "sym:querysource/handlers/query_stores.py#tenant_error_response",
    "sym:querysource/tenant_errors.py#TenantError",
    "sym:tests/handlers/test_management_pbac.py#test_manager_write_allowed_with_manage",
    "sym:tests/handlers/test_management_pbac.py#pbac_env",
    "sym:tests/handlers/test_management_pbac.py#_h",
    "sym:tests/handlers/conftest.py#FakeConn.fetch_one",
    "sym:tests/handlers/conftest.py#FakeQSConnection"
  ]
}
```

---

## Implementation Notes

Use the URL for PATCH and path POST. PUT requires a body slug even on a path. Collection POST uses the body. Reject disagreements with 400 before SQL. Preserve the management 404 and compare against the same slug on both paths. Copy the payload before filling an omitted POST slug.

Use the installed environment and run tests from the feature checkout with `PYTHONPATH=.` so imports resolve to that checkout. Keep helpers private and use typed signatures and Google-style docstrings.

---

## Implementation Blueprint

### Steps (in order)

1. Validate identity in the shared part of each verb because neither persistence path may target a different slug. Preserve selector parsing, method-specific missing-input responses and the slug:manage check.
2. When either dependency is missing check raw key membership after management authorization but before decoding, model defaults or connection acquisition. Render the actionable 400 through tenant_error_response.
3. Replace the three model-wide updates with the shared helper so a concurrent grant survives. Keep explicit nulls on other mutable fields, validation, server timestamps and insert defaults.
4. Seed the permitted PATCH fixture and distinguish a zero-row UPDATE from denial by asserting actual SQL. Keep neighboring verbs and deny cases independent.

### `querysource/handlers/manager.py` (MODIFY)

```python
# occurrences: 1 (grep -Fc "    async def _enforce_definition_access(" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:218 | `    async def _enforce_definition_access(self, slug: str | None, action: str) -> None:`
# occurrences: 1 (grep -Fc "    async def patch(self):" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:531 | `    async def patch(self):`
# occurrences: 1 (grep -Fc "    async def put(self):" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:795 | `    async def put(self):`
# occurrences: 1 (grep -Fc "    async def post(self):" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:911 | `    async def post(self):`
# occurrences: 6 (grep -Fc "db = self.request.app['qs_connection']" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:334, 490, 616, 744, 874, 998 | `                db = self.request.app['qs_connection']`
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from querysource.handlers.query_stores import tenant_error_response
from querysource.models import QueryModel
from querysource.tenant_errors import TenantError
from querysource.tenants import quote_identifier

# Add inside QueryManager before _enforce_definition_access.
async def _legacy_update(self, conn: Any, slug: str, data: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Update only explicitly supplied mutable model columns and return the row, or None if absent.

    Exclude attributes and query_slug. Validate and quote identifiers, bind values and keep the slug fixed.
    """
    # FILL IN: validate supplied mutable fields, quote Meta.schema, Meta.name and column names.
    # Bind values and the fixed slug. Use UPDATE ... RETURNING or SELECT for no changes (AC13).

# In each verb keep the management decision above the legacy guard.
# FILL IN: check slug agreement before any mutation. In legacy mode reject 'attributes' in data
# with invalid_api_key_groups and "Omit attributes when the definition repository is unavailable."
# The six pool references include reads and DELETE. Replace only these three write blocks:
# PATCH :616–618
# db = self.request.app['qs_connection']
# async with await db.acquire() as conn:
#     qry = self.get_model(**parameters)
# PUT :874–876
# db = self.request.app['qs_connection']
# async with await db.acquire() as conn:
#     # first: try to get if Slug exists:
# POST :998–1000
# db = self.request.app['qs_connection']
# async with await db.acquire() as conn:
#     ### first, validate data:
# Inside acquisition use row = await self._legacy_update(conn, canonical_slug, data)
# FILL IN: 404 for missing PATCH, 201 on PUT/POST insert, 202 on update, 200 on PATCH.
```

**Why**: Rejecting the raw field prevents all indirect grant writes. A narrow UPDATE retains columns changed after any earlier read.

### `tests/handlers/test_management_pbac.py` (MODIFY)

```python
# occurrences: 1 (grep -Fc "async def test_manager_write_allowed_with_manage(pbac_env, method):" tests/handlers/test_management_pbac.py)
# verified: tests/handlers/test_management_pbac.py:179 | `async def test_manager_write_allowed_with_manage(pbac_env, method):`
# In test_manager_write_allowed_with_manage before client.request, PATCH only:
# pool.fetch_one_handler = {"query_slug": "fixture_slug", "description": "x"}
# FILL IN: assert 200, body fields and bound UPDATE in pool.calls and pool.args_log.
# Leave the existing other-verb assertions intact. Add these cases in the same module.
from typing import Any

async def test_legacy_update_columns(pbac_env: tuple[Any, ...]) -> None:
    """Check legacy update columns."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_legacy_fallback_refuses_attributes(pbac_env: tuple[Any, ...]) -> None:
    """Check legacy fallback refuses attributes."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_legacy_edit_preserves_grant(pbac_env: tuple[Any, ...]) -> None:
    """Check legacy edit preserves grant."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_legacy_patch_missing_with_manage(pbac_env: tuple[Any, ...]) -> None:
    """Check legacy patch missing with manage."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.
```

**Why**: The fixture returns None by default. Only a seeded row proves that an authorized edit succeeds. Use a local pool spy to count acquisitions, including attempts that issue no SQL.

### FILL IN checklist

- [ ] Handle path-only POST and mismatch checks for all three verbs (AC11).
- [ ] Bind the narrow update and no-op read without client-controlled identifiers or a model-wide save (AC13).
- [ ] Simulate both missing dependencies and a concurrent grant. Separate absent-row 404 from access denial (AC4, AC13).

---

## Acceptance Criteria

- [ ] AC11 — Both paths agree on the authorized slug. Reject conflicts before reads or writes and keep PUT's body requirement.
- [ ] AC4, AC13 — For each dependency missing and each verb, any supplied attributes including null, {}, unrelated keys, object JSON or a mark get JSON 400 with exactly error_code and message before acquiring a connection. Tell the editor to omit the whole field.
- [ ] AC13 — Never assign attributes or query_slug in UPDATE. Validate model fields, bind values, honor timestamps, SELECT on no mutable fields and preserve grant changes made by another writer.
- [ ] Authorized PATCH succeeds with the updated row or explicitly returns 404 after zero rows. A denied editor reaches no SQL. PUT/POST keep create-on-miss and 201/202 statuses.
- [ ] AC9 — Run `ruff check querysource/handlers/manager.py tests/handlers/test_management_pbac.py` and the validation commands below. Record any skips or expected failures.

---

## Validation Commands

- `pytest tests/handlers/test_management_pbac.py tests/tenants/test_tenant_management_writes.py -q`

---

## Test Specification

- `test_legacy_update_columns` — only supplied mutable columns are bound, never attributes or identity. No mutable fields means SELECT only
- `test_legacy_fallback_refuses_attributes` — each missing dependency and verb, with null, empty object, unrelated keys, object JSON or explicit mark, returns JSON 400 before acquisition
- `test_legacy_edit_preserves_grant` — omitted attributes never appear in an update assignment, concurrent grant survives, insert and edit statuses unchanged
- `test_manager_write_allowed_with_manage` — existing legacy PATCH returns 200 and the updated row for an authorized editor
- `test_legacy_patch_missing_with_manage` — authorized PATCH on a missing row reaches SQL and returns 404. A PBAC denial returns 404 without SQL

For each dependency scenario use a fresh app or a request double. A present registry alone must still select legacy behavior. Cover path-only POST and conflicting path/body slugs on all three verbs in legacy mode. Assert the UPDATE assignment list, bound arguments, absence of full-model saves and the final stored grant. Keep the session-based editor/viewer distinctions.

---

## Agent Instructions

1. Start with `$sdd-start TASK-997` in the main checkout. Work only in the FEAT-190 feature worktree it provisions or reuses.
2. Read the spec, confirm dependencies are done in `sdd/tasks/index/query-slug-apikey-groups.json` and verify the codebase contract. Record the in-progress state through the workflow.
3. Complete the blueprint within the declared files. Resolve all FILL IN items before running validation and committing only scoped changes.
4. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD. Inspect and commit the resulting SDD state.

---

## Completion Note

Pending workflow finalization.
