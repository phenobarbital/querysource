# TASK-961: Group gate decorator `allow_groups`

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1. Today nothing checks the caller's group before a datasource write. navigator-auth's
`allowed_groups` cannot be used on view methods (spec §2), so QuerySource needs its own decorator.

---

## Scope

- Create `querysource/auth/group_gate.py` with `allow_groups(*groups)` for class-based view methods.
- Raise 401 without an identity and 403 when the identity is in none of the groups.
- Log exactly one WARNING per denial, following the spec's log contract.
- Create `tests/auth/test_group_gate.py` with the eight M1 tests of spec §4.

**NOT in scope**: applying the decorator to `DatasourceView` (TASK-964); any PBAC change; exporting it from `querysource/auth/__init__.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/auth/group_gate.py` | CREATE | The decorator and its private helpers |
| `tests/auth/test_group_gate.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from navigator_session import AUTH_SESSION_OBJECT           # value is the string "session"
from querysource.auth.request_gate import get_request_session  # request_gate.py:27
from aiohttp import web
```

### Existing Signatures to Use
```python
# querysource/auth/request_gate.py:27
async def get_request_session(request, *, logger, session_getter=None) -> SessionData | None:
    # Memoizes on request['user_session']. Returns None when there is no session or no session system.
    # Calls the module-level name `get_session`, so tests patch querysource.auth.request_gate.get_session.
# SessionData is dict-like: session.get(AUTH_SESSION_OBJECT, {}) is the userinfo dict;
# session.decode("user") returns the user object, and may raise AttributeError, TypeError or RuntimeError.
```

### Does NOT Exist
- ~~`navigator_auth.decorators.allow_groups`~~: the library function is `allowed_groups`, and it fails on view methods
- ~~`request.user_groups`~~, ~~`session.groups`~~: groups live in the userinfo dict or on the decoded user
- ~~`self.request` on a plain function handler~~: this decorator is only for view methods

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/auth/group_gate.py",
      "action": "CREATE"
    },
    {
      "path": "tests/auth/test_group_gate.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/auth/request_gate.py#get_request_session"
  ]
}
```

---

## Implementation Notes

- Fail closed: anything malformed means "no groups", never an exception and never access.
- A bare string is ONE group. `"ex_dba_revoked"` must not match `dba`.
- Fall back to the decoded user only when userinfo has **no `groups` key**. A present but malformed value means no groups.
- The `superuser` flag counts only when it `is True` and `superuser` is one of the allowed groups.
- Use `%r` for every request- or user-derived log value: it escapes newlines, so a crafted path cannot forge a log line.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Create the module from the block below. *Why*: names, status codes and log fields are fixed by the spec.
2. Complete `_group_names` and `_resolve_identity`. *Why*: they hold the edge cases that decide access.
3. Write the tests. *Why*: every row of the spec table for M1 is a security property.

### `querysource/auth/group_gate.py` (CREATE)
```python
"""Group authorization for class-based aiohttp view methods (FEAT-185)."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

from aiohttp import web
from navigator_session import AUTH_SESSION_OBJECT

from .request_gate import get_request_session

logger = logging.getLogger(__name__)

ViewMethod = Callable[..., Awaitable[web.StreamResponse]]
_SUPERUSER = "superuser"


def _group_names(raw: Any) -> frozenset[str]:
    """Return the lowercase group names in ``raw``; empty for any unsupported shape."""
    # FILL IN: str -> one group; list/tuple/set/frozenset -> each item; anything else -> empty.
    #   An item is a str, or an object whose `.group` (then `.group_name`) is a str; skip the rest.
    #   Strip, lowercase and drop blanks - bounded by spec §3 M1 "Group extraction".


def _resolve_identity(session: Any) -> tuple[bool, dict, frozenset[str], str]:
    """Return ``(has_identity, userinfo, groups, username)`` for a session that may be None."""
    # FILL IN: userinfo = session.get(AUTH_SESSION_OBJECT) if it is a dict, else {}.
    #   Decode the user inside try/except Exception -> None.
    #   has_identity = bool(userinfo) or user is not None.
    #   groups from userinfo when it has the "groups" key, else from user.groups.
    #   username: username, then user_id (userinfo first, then user), then "anonymous".


def allow_groups(*groups: str) -> Callable[[ViewMethod], ViewMethod]:
    """Restrict a class-based view method to members of any of the given groups.

    Matching is case-insensitive on whole names. The "superuser" group is also satisfied by a
    userinfo superuser/is_superuser value that is exactly True. Denials log one WARNING.

    Raises:
        ValueError: At decoration time, when no non-blank group is given.
        web.HTTPUnauthorized: The request carries no user identity.
        web.HTTPForbidden: The user belongs to none of the groups.
    """
    allowed = _group_names(groups)
    if not allowed:
        raise ValueError("allow_groups requires at least one group name")

    def decorator(method: ViewMethod) -> ViewMethod:
        @wraps(method)
        async def wrapper(self: Any, *args: Any, **kwargs: Any) -> web.StreamResponse:
            request = self.request
            session = await get_request_session(request, logger=logger)
            has_identity, userinfo, user_groups, username = _resolve_identity(session)
            is_superuser = _SUPERUSER in allowed and (
                userinfo.get("superuser") is True or userinfo.get("is_superuser") is True
            )
            if has_identity and (is_superuser or user_groups & allowed):
                return await method(self, *args, **kwargs)
            logger.warning(
                "Unauthorized access attempt: method=%r path=%r remote=%r user=%r groups=%r required=%r",
                request.method, request.path, request.remote, username,
                sorted(user_groups), sorted(allowed),
            )
            if not has_identity:
                raise web.HTTPUnauthorized()
            raise web.HTTPForbidden()

        return wrapper

    return decorator
```
**Why this shape**: `_group_names` is reused for the decorator arguments and the user's groups, so both normalize alike.
The check runs before the wrapped method, so no body is read and no connection is opened on a denial.

### FILL IN checklist
- [ ] `_group_names`: accepted shapes; bounded by spec §3 M1 "Group extraction"
- [ ] `_resolve_identity`: identity and fallback rules; bounded by spec §3 M1 "Identity"
- [ ] `tests/auth/test_group_gate.py`: test bodies; bounded by spec §4 M1 rows

---

## Acceptance Criteria

- [ ] Members of an allowed group, in any case, reach the method; arguments and the result pass through
- [ ] 401 without an identity and 403 for other groups; the method is not awaited
- [ ] Exactly one WARNING per denial, on one line, without body, headers or query string
- [ ] Malformed groups deny without raising a 500
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/auth/test_group_gate.py -q`

---

## Test Specification

```python
# tests/auth/test_group_gate.py
import logging
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_session import AUTH_SESSION_OBJECT

from querysource.auth.group_gate import allow_groups


class FakeSession(dict):
    """Dict-like session with a configurable decoded user."""

    def __init__(self, userinfo=None, user=None):
        super().__init__({AUTH_SESSION_OBJECT: userinfo} if userinfo is not None else {})
        self._user = user

    def decode(self, key):
        return self._user


@pytest.fixture
def call(monkeypatch):
    """Return (invoke, method); invoke(session, groups, path) runs a gated view method."""
    # FILL IN: patch "querysource.auth.request_gate.get_session" with AsyncMock(return_value=session),
    # build a tiny class with .request = make_mocked_request("PUT", path) and a gated method.


# FILL IN: test_allows_each_group, test_superuser_flag, test_denies_other_group,
# test_denies_without_identity (None, empty session, get_session raising RuntimeError),
# test_group_shapes, test_user_object_fallback, test_log_is_single_line, test_requires_a_group.
# Use caplog.at_level(logging.WARNING, logger="querysource.auth.group_gate").
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-961 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 246.8s · Tokens: n/a. Review fix 653946da: userinfo was ignored for the real SessionData (a MutableMapping, not a dict); feedback coder-feedback:be7e78023f662628ff29c9d5; regression test added. Merge-tier validation green. `task finalize` was unavailable (durable root read-only), so this note is hand-written.

**Deviations from spec**: none
