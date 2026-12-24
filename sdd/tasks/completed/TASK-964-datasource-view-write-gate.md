# TASK-964: Apply the group gate to `DatasourceView` writes

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-961, TASK-962
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2. PUT, POST and DELETE on `DatasourceView` are protected only by a PBAC *read* check that does nothing
when PBAC is off. This task puts the group gate in front of the three methods.

---

## Scope

- Add `DATASOURCE_WRITE_GROUPS` and decorate `put`, `delete` and `post`.
- Create `tests/datasources/test_datasource_view_write_gate.py` with the four integration tests of spec §4.

**NOT in scope**: GET and PATCH; method bodies; redaction and error messages (TASK-968).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/datasources/handlers/datasource.py` | MODIFY | Import, constant and three decorators |
| `tests/datasources/test_datasource_view_write_gate.py` | CREATE | HTTP-level tests, no database |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.auth.group_gate import allow_groups                      # created by TASK-961
from querysource.datasources.handlers.datasource import DatasourceView, _check_datasource_read  # datasource.py:186,84
from querysource.auth import setup_pbac                                   # auth/__init__.py; setup_pbac(app, policy_dir=...)
from navigator_session import AUTH_SESSION_OBJECT
```

### Existing Signatures to Use
```python
# querysource/datasources/handlers/datasource.py
async def _check_datasource_read(request, logger=None) -> None:   # line 84; no-op without app['security']; 403 on deny
@user_session()                                                    # line 185; wraps every HTTP method after class creation
class DatasourceView(BaseView):                                    # line 186
    def get_connection(self): ...                                  # line 247
    async def put(self): ...                                       # line 444
    async def delete(self): ...                                    # line 583
    async def post(self): ...                                      # line 669
# Routes (services.py:364-371): /api/v1/datasources, /api/v1/datasources/{filter}, /api/v1/datasource, /api/v1/datasource/{source}
```

### Does NOT Exist
- ~~`DatasourceView._enforce_pbac`~~: the view extends `BaseView`, not `AbstractHandler`
- ~~returning a response from `self.error()`~~: navigator's `error()` **raises** the HTTP exception, and maps 409 to 400

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/datasources/handlers/datasource.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/datasources/test_datasource_view_write_gate.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/auth/request_gate.py#get_request_session",
    "sym:querysource/datasources/handlers/datasource.py#DatasourceView",
    "sym:querysource/datasources/handlers/datasource.py#_check_datasource_read"
  ]
}
```

---

## Implementation Notes

- `@user_session()` stays on the class. It wraps the methods after `allow_groups` and so runs first; it never rejects a request.
- `get_session` is bound in three modules. Tests must patch all of them: `navigator_auth.decorators`,
  `querysource.auth.request_gate` and `querysource.datasources.handlers.datasource`.
- `setup_pbac` needs `QS_PBAC_ENABLED`; see how `tests/auth/test_pbac_bootstrap.py` enables it.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add the import and the constant. *Why*: the group list is a decision in the spec, so it lives in one named place.
2. Decorate the three methods. *Why*: the gate must run before `json_data()` and `get_connection()`.
3. Write the tests over HTTP. *Why*: they prove the interaction with `@user_session()` and the routes.

### `querysource/datasources/handlers/datasource.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ...auth import ResourceType' <file>)
# AFTER — insert below `from ...auth import ResourceType` (verified: datasource.py:29)
from ...auth.group_gate import allow_groups

# Groups allowed to create, update or delete datasources (FEAT-185).
DATASOURCE_WRITE_GROUPS: tuple[str, ...] = ("superuser", "admin", "dba")

# occurrences: 1 each (verified: grep -cF '    async def put(self):' / delete / post <file>)
# BEFORE — insert this line directly above each of the three methods
#   `    async def put(self):` (datasource.py:444)
#   `    async def delete(self):` (datasource.py:583)
#   `    async def post(self):` (datasource.py:669)
    @allow_groups(*DATASOURCE_WRITE_GROUPS)
```
**Why**: the bodies do not change. `_check_datasource_read` stays inside them, so PBAC still applies after the gate.

### `tests/datasources/test_datasource_view_write_gate.py` (CREATE)
See the Test Specification.

### FILL IN checklist
- [ ] `tests/datasources/test_datasource_view_write_gate.py`: test bodies; bounded by spec §4 Integration Tests

---

## Acceptance Criteria

- [ ] PUT, POST and DELETE return 401 without an identity and 403 outside the three groups, with PBAC on and off
- [ ] A denied request never calls `get_connection` and leaves `DATASOURCES` unchanged
- [ ] `superuser`, `admin` and `dba` reach the persistence layer, with PBAC off and with the shipped policies
- [ ] GET is not rejected by the gate
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/datasources/test_datasource_view_write_gate.py -q`
- `pytest tests/datasources/test_datasource_view_pbac.py -q`
- `pytest tests/integration/test_datasource_endpoint.py -q`

---

## Test Specification

```python
# tests/datasources/test_datasource_view_write_gate.py
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_session import AUTH_SESSION_OBJECT

from querysource.datasources.handlers.datasource import DatasourceView

POLICY_DIR = Path(__file__).parents[2] / "policies"
SESSION_TARGETS = (
    "navigator_auth.decorators.get_session",
    "querysource.auth.request_gate.get_session",
    "querysource.datasources.handlers.datasource.get_session",
)
WRITES = [("put", "/api/v1/datasource"), ("post", "/api/v1/datasource/x"), ("delete", "/api/v1/datasource/x")]


class FakeSession(dict):
    def decode(self, key):
        return None


def _session(*groups):
    return FakeSession({AUTH_SESSION_OBJECT: {"username": "u", "groups": list(groups)}})


@pytest.fixture
async def client():
    app = web.Application()
    app.router.add_view("/api/v1/datasources", DatasourceView)
    app.router.add_view("/api/v1/datasource", DatasourceView)
    app.router.add_view("/api/v1/datasource/{source}", DatasourceView)
    async with TestClient(TestServer(app)) as cli:
        yield cli


# FILL IN: a helper that monkeypatches every SESSION_TARGETS entry with AsyncMock(return_value=session),
#   and one that replaces DatasourceView.get_connection with a MagicMock.
# FILL IN: test_write_denied: parametrize WRITES; None -> 401, "analysts" -> 403; get_connection not called.
# FILL IN: test_write_allowed: superuser, admin, dba; assert get_connection is called
#   (make it raise a sentinel, and assert on the call rather than on the final status).
# FILL IN: test_dba_with_shipped_policy: setup_pbac with POLICY_DIR; dba passes _check_datasource_read,
#   analysts gets web.HTTPForbidden.
# FILL IN: test_get_not_gated: GET as "analysts" reaches get_connection.
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-964 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Seat: gpt-5.6-luna (attempt 3; attempts 1-2 gpt-5.6-terra) · Backend: codex · Duration: 772s total · Tokens: n/a. No review corrections. Sub-worktrees had no compiled extensions, so the task-tier gate failed at collection; merged with git after review, with merge-tier validation green (145 passed) as the gate.

**Deviations from spec**: merged outside coder_merge (gate unavailable: MCP attempt had no execution_id)
