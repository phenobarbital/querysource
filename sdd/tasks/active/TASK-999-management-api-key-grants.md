# TASK-999: Authorize repository-backed management writes

**Feature**: FEAT-190 - API-key groups on stored query definitions
**Spec**: `sdd/specs/query-slug-apikey-groups.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (4h)
**Depends-on**: TASK-995, TASK-996, TASK-997
**Assigned-to**: unassigned

---

## Context

Spec §3 M3, repository path. A management decision permits ordinary edits, while only a positive target-specific grant decision may change groups. Compare the actual grant inside the repository transaction.

TASK-995 supplies policies/slugs.yaml for real evaluator tests. TASK-996 supplies api_key_groups_authorized on patch and upsert. TASK-997 establishes canonical slug handling and edits the same QueryManager methods in querysource/handlers/manager.py.

---

## Scope

**Ladder**: M3: management API · R7 · `enforce_request_pbac` at `querysource/auth/request_gate.py:65` and `tenant_error_response` at `querysource/handlers/query_stores.py:24`. Does NOT Exist `_legacy_update` (query: `rg 'def _legacy_update' querysource/handlers`) · G3, AC4, AC7, AC8, AC11, AC13 · Grant decision, handler wiring and selective legacy writes · ~110 LOC (module estimate)

- Implement _may_grant_api_keys and wire PATCH, PUT and POST to the repository with explicit authority.
- Test the real management and grant policies, typed errors, identity consistency and job synchronization with aiohttp.

**NOT in scope**: Rewriting the completed legacy helper, changing shared PBAC machinery, editing policy files, changing the database or generating host policies.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/manager.py` | MODIFY | Grant decision and three repository call sites |
| `tests/handlers/test_management_api_key_groups.py` | CREATE | Real PBAC and handler integration tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `e8efb826`. Recheck the named anchors after dependency commits.

### Verified Imports

```python
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from querysource.api_key_groups import decode_attributes, declares_api_key_groups
from querysource.auth import ResourceType
from querysource.auth.request_gate import enforce_request_pbac
from querysource.handlers.query_stores import tenant_error_response
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity

# New test module
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth.conf import AUTH_SESSION_OBJECT

from querysource.auth import setup_pbac
from querysource.handlers.manager import QueryManager
from querysource.repositories import DefinitionRepository
from querysource.tenants import TenantRegistry
```

The decoder and declaration check arrive transitively through TASK-996. Reuse imports already present after TASK-997. ResourceType and setup_pbac are exported in `querysource/auth/__init__.py:17–19`. Mirror the imports at `tests/handlers/test_management_pbac.py:11–22`.

### Existing Signatures to Use

- `querysource/handlers/manager.py:531` · `QueryManager.patch` — `async def patch(self):`
- `querysource/handlers/manager.py:795` · `QueryManager.put` — `async def put(self):`
- `querysource/handlers/manager.py:911` · `QueryManager.post` — `async def post(self):`
- `querysource/handlers/manager.py:218` · `QueryManager._enforce_definition_access` — `async def _enforce_definition_access(self, slug: str | None, action: str) -> None:`
- `querysource/handlers/manager.py:153` · `QueryManager._enforce_scheduler_grant` — `async def _enforce_scheduler_grant( self, repo: DefinitionRepository, identity: QueryIdentity, data: dict, ) -> None:`
- `querysource/handlers/manager.py:50` · `QueryManager._run_as_context` — `async def _run_as_context(self) -> tuple[int | None, dict]:`
- `querysource/handlers/manager.py:232` · `QueryManager._sync_definition_jobs` — `async def _sync_definition_jobs(self, identity: QueryIdentity) -> bool:`
- `querysource/auth/request_gate.py:65` · `enforce_request_pbac` — `async def enforce_request_pbac( request: web.Request, resource_type: Any, resource_name: str, action: str, *, logger: logging.Logger, session_resolver: SessionResolver | None = None, allow_sessionless: bool | None = None, ) -> None:`
- `querysource/handlers/query_stores.py:24` · `tenant_error_response` — `def tenant_error_response(exc: TenantError) -> web.Response:`
- `querysource/auth/pbac.py:57` · `setup_pbac` — `def setup_pbac( app: web.Application, policy_dir: str = "policies", cache_ttl: int = 300, ) -> tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]:`
- `querysource/auth/_resource_types.py:36` · `ResourceType` — `class ResourceType:  # fallback when navigator-auth lacks the type`
- `querysource/tenants.py:45` · `QueryIdentity` — `class QueryIdentity:`
- `querysource/tenants.py:394` · `TenantRegistry.resolve` — `def resolve(self, tenant: str | None = None) -> QueryStore:`
- `querysource/tenant_errors.py:22` · `TenantError` — `class TenantError(QueryException):`
- `querysource/repositories/definitions.py:519` · `DefinitionRepository.patch` — `async def patch( self, identity: QueryIdentity, data: Mapping[str, Any], *, run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> Mapping[str, Any]:`
- `querysource/repositories/definitions.py:451` · `DefinitionRepository.upsert` — `async def upsert( self, identity: QueryIdentity, data: Mapping[str, Any], *, run_as_actor: int | None = None, request_info: Mapping[str, Any] | None = None, ) -> tuple[Mapping[str, Any], bool]:`
- `tests/handlers/test_management_pbac.py:75` · `pbac_env` — `async def pbac_env(tmp_path):`
- `tests/handlers/test_management_pbac.py:55` · `_session_mw` — `async def _session_mw(request: web.Request, handler):`
- `tests/handlers/test_management_pbac.py:63` · `_routes` — `def _routes(app: web.Application) -> None:`
- `tests/tenants/test_run_as_repository_audit.py:43` · `_TxConn.fetch_one` — `async def fetch_one(self, sql, *args, **kwargs):`

### Does NOT Exist

- The existing request gate returns without making a decision when security is missing. A normal return alone cannot establish grant authority.
- The original repository signatures lack the grant keyword. Use the signatures delivered by TASK-996. A missing evaluator under an active guardian still denies management.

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
      "path": "tests/handlers/test_management_api_key_groups.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/manager.py#QueryManager.patch",
    "sym:querysource/handlers/manager.py#QueryManager.put",
    "sym:querysource/handlers/manager.py#QueryManager.post",
    "sym:querysource/handlers/manager.py#QueryManager._enforce_definition_access",
    "sym:querysource/handlers/manager.py#QueryManager._enforce_scheduler_grant",
    "sym:querysource/handlers/manager.py#QueryManager._run_as_context",
    "sym:querysource/handlers/manager.py#QueryManager._sync_definition_jobs",
    "sym:querysource/auth/request_gate.py#enforce_request_pbac",
    "sym:querysource/handlers/query_stores.py#tenant_error_response",
    "sym:querysource/auth/pbac.py#setup_pbac",
    "sym:querysource/auth/_resource_types.py#ResourceType",
    "sym:querysource/tenants.py#QueryIdentity",
    "sym:querysource/tenants.py#TenantRegistry.resolve",
    "sym:querysource/tenant_errors.py#TenantError",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.patch",
    "sym:querysource/repositories/definitions.py#DefinitionRepository.upsert",
    "sym:tests/handlers/test_management_pbac.py#pbac_env",
    "sym:tests/handlers/test_management_pbac.py#_session_mw",
    "sym:tests/handlers/test_management_pbac.py#_routes",
    "sym:tests/tenants/test_run_as_repository_audit.py#_TxConn.fetch_one"
  ]
}
```

---

## Implementation Notes

The anchor counts below refer to the planning revision. Locate each site again in the verb after TASK-997. Preserve shared identity validation, 404 on slug:manage denial and omission of legacy attributes. Do not infer a declaration from the defaulted model.

Use the installed environment and run tests from the feature checkout with `PYTHONPATH=.` so imports resolve to that checkout. Keep helpers private and use typed signatures and Google-style docstrings.

---

## Implementation Blueprint

### Steps (in order)

1. Keep one canonical slug and the existing management decision. Decode supplied attributes on a payload copy after management succeeds, before invoking scheduler or grant checks. Malformed input must reach the JSON renderer.
2. Require a declared key and both app security objects before calling the grant gate. Treat its HTTPNotFound as false. Let unexpected failures abort the write. Pass the boolean even on denial, since an unchanged set may still be allowed.
3. Preserve scheduler checks, actor and request info. Pass the keyword to each repository write. Synchronize jobs only after success and preserve status codes and scheduler failure headers.
4. Return tenant_error_response for both new codes, a missed PATCH lock and a vanished conflict winner. Keep unrelated exception paths and DELETE intact.
5. Use the real evaluator and a real repository over a scripted connection to assert returned JSON, SQL and sync side effects, including denied changes and same-set writes.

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
# occurrences: 4 (grep -Fc "            except TenantError as err:" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:596, 715, 860, 983 | `            except TenantError as err:`
# occurrences: 3 (grep -Fc "identity, data, run_as_actor=actor, request_info=info" querysource/handlers/manager.py)
# verified: querysource/handlers/manager.py:583, 846, 969 | `                    identity, data, run_as_actor=actor, request_info=info`
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from querysource.api_key_groups import decode_attributes, declares_api_key_groups
from querysource.auth import ResourceType
from querysource.auth.request_gate import enforce_request_pbac
from querysource.handlers.query_stores import tenant_error_response
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity

# Add inside QueryManager beside _enforce_definition_access.
# querysource/handlers/manager.py  (modifies class QueryManager, verified: :47)
async def _may_grant_api_keys(self, slug: str, data: Mapping[str, Any]) -> bool:
    """Return whether this caller may change the slug's API-key groups.

    Return False for an omitted key, missing guardian or missing evaluator. Otherwise check slug:grant_apikey
    with enforce_request_pbac. Return True only on success. Convert web.HTTPNotFound to False and propagate
    unexpected failures before writing.
    """
    # FILL IN: return False for absent declaration, security or policy_evaluator (AC7).
    # await enforce_request_pbac(self.request, ResourceType.SLUG, slug,
    #                            "slug:grant_apikey", logger=self.logger)
    # FILL IN: convert only the grant gate's HTTPNotFound to False.

# Match within PATCH :581–584, PUT :844–847 and POST :967–970.
# actor, info = await self._run_as_context()
# result = await repo.patch(                 # PATCH only
#     identity, data, run_as_actor=actor, request_info=info
# )
# result, is_created = await repo.upsert(    # PUT and POST
#     identity, data, run_as_actor=actor, request_info=info
# )
# FILL IN: before scheduler validation decode supplied attributes and obtain
# authorized = await self._may_grant_api_keys(identity.slug, data)
# Pass api_key_groups_authorized=authorized in all three calls.

# Only the handlers at :596, :860 and :983 have this preceding context:
# except web.HTTPNotFound:
#     raise
# except TenantError as err:
# FILL IN: return tenant_error_response(err) for the specified JSON errors (AC4, AC12).
# Leave the fourth occurrence in DELETE :715 untouched.
```

**Why**: The gate supplies authority and the repository owns the locked comparison. Keeping the two denials separate prevents a grant denial from blocking a normal edit.

### `tests/handlers/test_management_api_key_groups.py` (CREATE)

```python
"""Exercise grants with shipped policies, aiohttp and a real definition repository."""
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth.conf import AUTH_SESSION_OBJECT

from querysource.auth import setup_pbac
from querysource.handlers.manager import QueryManager
from querysource.repositories import DefinitionRepository
from querysource.tenants import TenantRegistry

@pytest_asyncio.fixture
async def grant_app() -> AsyncIterator[dict[str, Any]]:
    """Yield a client, app, recorded SQL, transaction state and scheduler spy."""
    # FILL IN: real setup_pbac, request sessions, both dependencies, scripted rows
    # and a bounded client lifetime. Allow explicit disabled and failed bootstrap cases.

async def test_superuser_marks_slug(grant_app: dict[str, Any]) -> None:
    """Check superuser marks slug."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_admin_cannot_mark(grant_app: dict[str, Any]) -> None:
    """Check the `admin` group holds `slug:manage`, adding, changing or clearing a mark answers 403."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_admin_edits_marked_slug(grant_app: dict[str, Any]) -> None:
    """Check the same admin changes the description, or sends the mark back unchanged, and gets 200."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_put_and_post_same_rules(grant_app: dict[str, Any]) -> None:
    """Check the rules hold on the three write verbs."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_slug_agreement(grant_app: dict[str, Any]) -> None:
    """Check slug agreement."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_grant_requires_active_pbac(grant_app: dict[str, Any]) -> None:
    """Check grant requires active pbac."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_management_group_error_json(grant_app: dict[str, Any]) -> None:
    """Check management group error json."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.
```

**Why**: The existing editor fixture lacks a registry and tests a different policy directory. Use both app dependencies and shipped YAML so the new path cannot silently fall back to legacy.

### FILL IN checklist

- [ ] Check declaration presence including [] and null, identity binding, bootstrap failure and disabled PBAC (AC1–AC4, AC7, AC11).
- [ ] Verify HTTP response shape, unchanged success statuses and 404/503 boundaries (AC4, AC12).
- [ ] Record the bound slug, authority, scheduler, actor, transaction and sync calls (AC8, AC11).

---

## Acceptance Criteria

- [ ] AC1–AC3, AC7 — Superuser group can add, replace and clear. Admin can edit and send a normalized same set. Changed grants return 403 for admin, disabled PBAC and failed bootstrap after management permits. A missing evaluator with active security preserves 404.
- [ ] AC4, AC5 — All verbs produce application/json with exactly error_code and actionable message for invalid_api_key_groups (400) or api_key_groups_forbidden (403). Nondefault declarations and malformed data receive 400 before permission comparison. No partial update or job sync on failure.
- [ ] AC8, AC11 — Test path-only POST, collection POST, PUT body requirement and mismatches. Assert management, grant, scheduler, QueryIdentity, lock, persistence and audit agree on the target. PATCH remains 200 and PUT/POST remain 201 or 202 on successful sync.
- [ ] AC12, AC13 — Missed PATCH lock returns 404 and vanished conflict winner returns 503. Preserve the legacy guard, management denial and unrelated errors.
- [ ] AC9 — Run `ruff check querysource/handlers/manager.py tests/handlers/test_management_api_key_groups.py` and the validation commands below. Record any skips or expected failures.

---

## Validation Commands

- `pytest tests/handlers/test_management_api_key_groups.py tests/tenants/test_tenant_management_writes.py -q`
- `pytest tests/test_manager_scheduler_gate.py tests/test_scheduler_sync_gate.py -q`

---

## Test Specification

- `test_superuser_marks_slug` — real evaluator with the shipped policies, add, replace and clear groups via PATCH with 200 and a positive grant decision
- `test_admin_cannot_mark` — the `admin` group holds `slug:manage`; adding, changing or clearing a mark answers 403
- `test_admin_edits_marked_slug` — the same admin changes the description, or sends the mark back unchanged, and gets 200
- `test_put_and_post_same_rules` — the rules hold on the three write verbs
- `test_slug_agreement` — path-only POST reaches real repository validation and succeeds, mismatches fail before SQL on all verbs
- `test_grant_requires_active_pbac` — disabled or failed bootstrap denies changes with 403 but permits identical sets when management is allowed. A missing evaluator with an active guardian preserves the management 404
- `test_management_group_error_json` — on all verbs parse 400 and 403 as JSON, assert exact error_code and actionable message, no other field persisted or jobs synced

Use numeric session IDs with superuser and admin groups and a flag-only case. Verify real evaluator bootstrapping for positive cases. Test an explicit empty list and null, malformed JSON, a non-object, omission and grant changes combined with a description edit. Check the response content type and the complete JSON key set.

---

## Agent Instructions

1. Start with `$sdd-start TASK-999` in the main checkout. Work only in the FEAT-190 feature worktree it provisions or reuses.
2. Read the spec, confirm dependencies are done in `sdd/tasks/index/query-slug-apikey-groups.json` and verify the codebase contract. Record the in-progress state through the workflow.
3. Complete the blueprint within the declared files. Resolve all FILL IN items before running validation and committing only scoped changes.
4. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD. Inspect and commit the resulting SDD state.

---

## Completion Note

Pending workflow finalization.
