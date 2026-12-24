---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, permissions, datasources, pbac, audit-log]
docs:
  policy: none
---

# Feature Specification: Restrict datasource writes to superuser and dba

**Feature ID**: FEAT-185
**Date**: 2026-12-24
**Author**: Jesus Lara
**Status**: draft
**Target version**: 5.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

Any caller who reaches `/api/v1/datasource` can create rows in `public.datasources`.
`DatasourceView.put`, `.post` and `.delete` are protected only by `_check_datasource_read`, which has two gaps:

1. **PBAC disabled**: when `app['security']` is absent the check returns immediately, so there is no authorization at all.
2. **PBAC enabled**: the check evaluates the **read** action (`datasource:read`). Permission to read is
   permission to write and delete.

The class is decorated with `@user_session()`, which attaches the session but never rejects a request.
A datasource row holds credentials and a connection target, and a successful write also replaces the live driver in
`DATASOURCES`, so an unauthorized write can redirect queries. Denials today are logged at INFO, without the user.

### Goals
- Only members of `superuser` or `dba` can create, update or delete datasources (PUT, POST, DELETE).
- The restriction applies whether or not PBAC is enabled.
- Every rejected attempt emits one WARNING log line identifying who tried what.
- A `dba` user can write with PBAC enabled, through a shipped default policy.

### Non-Goals (explicitly out of scope)
- GET behaviour: `_check_datasource_read` and list filtering are unchanged.
- PATCH: it raises `NotImplementedError` and writes nothing. Whoever implements it must add the gate.
- `DatasourceDrivers` endpoints (`/api/v1/datasources/driver/{driver}`): they do not write to the table.
- Writes that bypass this view: raw SQL, MultiQuery destinations, direct database access (see §8).
- A new PBAC action such as `datasource:manage`, and making the group list configurable.

---

## Governing Decisions

Decision audit not configured in this repository.

---

## 2. Architectural Design

### Overview

A new decorator, `allow_groups(*groups)`, is applied to `put`, `post` and `delete` with `superuser` and `dba`.
It runs before the request body is read and before any database connection is opened.

1. Resolve the session with the existing `get_request_session`.
2. Extract groups from the session userinfo, falling back to the decoded `user` object.
3. Allow when a group matches (case-insensitive), or when `superuser` is an allowed group and the userinfo has
   `superuser` or `is_superuser` set to exactly `True`.
4. Otherwise log a WARNING and raise **401** when there is no identity, or **403** when the identity lacks the group.

The gate fails closed: a missing session system, malformed groups or an undecodable user all mean deny.

**navigator-auth's `allowed_groups` is not used**, for reasons verified on the installed 0.29.0:
- On a view method it takes `args[-1]`, which is the view and not the request, and fails with
  `AttributeError: 'V' object has no attribute 'method'`.
- On the class it would restrict GET too, and it replaces the class with a function.
- It answers 401 to authenticated users, ignores the `superuser` flag and logs nothing.

**PBAC still applies after the group gate.** `_check_datasource_read` stays in the three methods. The default
`admin_full_access` policy covers `superuser` and `admin` only, so a `dba` would pass the group gate and then get 403.
A new `dba_datasource_management` policy in `policies/defaults.yaml` grants `dba` the read and list actions.

| Caller | PBAC off | PBAC on (shipped policies) |
|---|---|---|
| No session | 401 + WARNING | 401 + WARNING |
| Authenticated, other group (including `admin`) | 403 + WARNING | 403 + WARNING |
| `dba` | allowed | allowed |
| `superuser` group | allowed | allowed |
| `superuser: True` flag without the group | allowed by the gate | gate passes, then PBAC policies decide |

### Component Diagram
```
PUT/POST/DELETE /api/v1/datasource[s]
  → @user_session()                     (existing)
  → @allow_groups("superuser", "dba")   (new) ── denied → WARNING + 401/403
  → _check_datasource_read()            (existing, PBAC)
  → DataSource insert/update/delete
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatasourceView.put/post/delete` | modifies | decorator only; bodies unchanged |
| `get_request_session` | uses | memoized session lookup |
| `policies/defaults.yaml` | extends | one additional policy |

### Data Models
None.

### New Public Interfaces
```python
def allow_groups(*groups: str) -> Callable[[ViewMethod], ViewMethod]: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: group gate | yes | signature, allow rules, status codes and log fields fixed below | — |
| M2: view wiring | yes | constant and three decorator lines | — |
| M3: policy and docs | yes | policy content fixed below | — |

### Module 1: Group gate
- **Path**: `querysource/auth/group_gate.py` (new)
- **Responsibility**: Group authorization for class-based view methods, with a warning on every denial.
- **Depends on**: existing `querysource/auth/request_gate.py`
- **Interface Skeleton**:
  ```python
  # querysource/auth/group_gate.py  (new)
  from navigator_session import AUTH_SESSION_OBJECT   # verified: navigator_session/__init__.py:27
  from .request_gate import get_request_session       # verified: querysource/auth/request_gate.py:27

  logger = logging.getLogger(__name__)
  ViewMethod = Callable[..., Awaitable[web.StreamResponse]]

  def allow_groups(*groups: str) -> Callable[[ViewMethod], ViewMethod]:
      """Restrict a class-based view method to members of any of the given groups.

      Matching is case-insensitive on whole names. The "superuser" group is also satisfied by a
      userinfo superuser/is_superuser value that is exactly True. Denials log one WARNING.

      Raises:
          ValueError: At decoration time, when no non-blank group is given.
          web.HTTPUnauthorized: The request carries no user identity.
          web.HTTPForbidden: The user belongs to none of the groups.
      """
  ```
- **Group extraction**: accept list, tuple, set or frozenset; a bare string is **one** group (never iterate or
  substring-match it); anything else is empty. Use `session.decode("user").groups` (`.group`, then `.group_name`) only
  when userinfo has no `groups` key.
- **Identity**: absent when the session is `None`, or has neither a non-empty userinfo dict nor a decodable user.
- **Log contract**: one WARNING starting `Unauthorized access attempt`, with method, path, remote address, user
  (username, then user_id, then `anonymous`), user groups and required groups. Use lazy `%` arguments and `%r` for every
  request- or user-derived value, so encoded newlines cannot forge log lines. Never log the body, headers or query string.

### Module 2: Datasource view wiring
- **Path**: `querysource/datasources/handlers/datasource.py` (modify)
- **Responsibility**: Apply the gate to the three write methods.
- **Depends on**: Module 1 (`allow_groups`)
- **Interface Skeleton**:
  ```python
  from ...auth.group_gate import allow_groups
  DATASOURCE_WRITE_GROUPS: tuple[str, ...] = ("superuser", "dba")

  class DatasourceView(BaseView):                 # verified: datasource.py:186
      @allow_groups(*DATASOURCE_WRITE_GROUPS)
      async def put(self): ...                    # verified: datasource.py:444
      @allow_groups(*DATASOURCE_WRITE_GROUPS)
      async def delete(self): ...                 # verified: datasource.py:583
      @allow_groups(*DATASOURCE_WRITE_GROUPS)
      async def post(self): ...                   # verified: datasource.py:669
  ```

### Module 3: Default policy and documentation
- **Path**: `policies/defaults.yaml`, `policies/HARDENING.md`, `CHANGES.rst` (modify)
- **Responsibility**: Let `dba` through PBAC; document the restriction and the upgrade step.
- **Depends on**: none
- **Policy contract**:
  ```yaml
  - name: dba_datasource_management
    effect: allow
    description: "DBA group may read and list datasources; writes are also gated by group."
    resources: ["datasource:*"]
    actions: ["datasource:read", "datasource:list"]
    subjects:
      groups: [dba]
    priority: 50
  ```
  It is deliberately not `enforcing`, so sites can restrict it with a higher-priority policy.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_allows_each_group` | M1 | `superuser`, `dba` and `DBA` reach the method; arguments and result pass through |
| `test_superuser_flag` | M1 | `True` allows; `"true"` and `1` do not; the flag does not count if `superuser` is not an allowed group |
| `test_denies_other_group` | M1 | 403, method not awaited, exactly one WARNING with the contract fields |
| `test_denies_without_identity` | M1 | no session, empty session and missing session system each give 401 + WARNING |
| `test_group_shapes` | M1 | `"dba"` allows; `"ex_dba_revoked"`, `None` and a dict deny without a 500 |
| `test_user_object_fallback` | M1 | groups come from the decoded user when userinfo has no `groups` |
| `test_log_is_single_line` | M1 | newlines in the path or username do not create extra log lines |
| `test_requires_a_group` | M1 | `allow_groups()` raises `ValueError` |
| `test_dba_policy` | M3 | the policy exists and grants exactly read and list to `dba` |

### Integration Tests

| Test | Description |
|---|---|
| `test_write_denied` | PUT, POST and DELETE over HTTP, PBAC off: 401 without session, 403 for `analysts` and `admin`; `get_connection` never called |
| `test_write_allowed` | `dba` and `superuser` reach the mocked persistence layer, PBAC off and on |
| `test_dba_with_shipped_policy` | `dba` passes `_check_datasource_read` with a real evaluator loading `policies/defaults.yaml` |
| `test_get_not_gated` | GET by a non-member is not rejected by the group gate |

### Validation Contract

tests:
- tests/auth/test_group_gate.py
- tests/datasources/test_datasource_view_write_gate.py
- tests/datasources/test_datasource_view_pbac.py
- tests/integration/test_datasource_endpoint.py
- tests/unit/test_datasource_redaction.py
- tests/policies/test_default_policies_load.py
markers: none

### Test Data / Fixtures

Patch `get_session` where each module binds it: `navigator_auth.decorators`, `querysource.auth.request_gate` and
`querysource.datasources.handlers.datasource`. Session userinfo lives under `session[AUTH_SESSION_OBJECT]`; the flat
dicts in `tests/integration/test_pbac_listing.py` do not have that shape. No live database is needed.

---

## 5. Acceptance Criteria

- [ ] PUT, POST and DELETE on every `DatasourceView` route return 403 to an authenticated user outside `superuser` and `dba`, with PBAC on and off.
- [ ] The same requests without a user identity return 401.
- [ ] A denied request opens no database connection and leaves `DATASOURCES` unchanged.
- [ ] Each denial emits exactly one WARNING with user, method, path, remote address, user groups and required groups, and no payload or credentials.
- [ ] `dba` and `superuser` members can create, update and delete, with PBAC off and with PBAC on using the shipped policies.
- [ ] GET responses are unchanged.
- [ ] `CHANGES.rst` and `policies/HARDENING.md` state the new restriction, the effect on `admin`, and the policy to add to custom policy directories.
- [ ] All tests in the Validation Contract pass, and `ruff check` reports no new findings in the changed files.

---

## 6. Codebase Contract

### Verified Imports
```python
from navigator_session import AUTH_SESSION_OBJECT, SessionData, get_session
from navigator_auth.decorators import is_authenticated, user_session   # datasource.py:18-21
from querysource.auth.request_gate import get_request_session          # request_gate.py:27
from querysource.datasources.handlers.datasource import DatasourceView  # handlers/__init__.py:2
```

### Existing Class Signatures
```python
# querysource/auth/request_gate.py
async def get_request_session(request, *, logger, session_getter=None) -> SessionData | None:  # line 27
    # memoizes on request['user_session']; returns None when the session system is missing

# querysource/datasources/handlers/datasource.py
async def _check_datasource_read(request: web.Request, logger=None) -> None:  # line 84
    # no-op without app['security']; 404 without session or evaluator; 403 on deny

@user_session()                                  # line 185
class DatasourceView(BaseView):                  # line 186
    def get_connection(self): ...                # line 247
    async def get(self) -> web.Response: ...     # line 291
    async def put(self): ...                     # line 444, insert at 537
    async def delete(self): ...                  # line 583
    async def post(self): ...                    # line 669, update at 805, insert at 808
    async def patch(self): ...                   # line 832, NotImplementedError
```

Routes (`querysource/services.py:364-371`): `/api/v1/datasources`, `/api/v1/datasources/{filter}`,
`/api/v1/datasource` and `/api/v1/datasource/{source}` all map to `DatasourceView`, so all four accept writes.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `allow_groups` | `get_request_session` | awaited call | `querysource/auth/request_gate.py:27` |
| `DatasourceView.put/delete/post` | `allow_groups` | decorator | `datasource.py:444,583,669` |

### Does NOT Exist (Anti-Hallucination)
- `navigator_auth.decorators.allow_groups`: the library function is `allowed_groups`, and it is unusable here (§2).
- `DatasourceView._enforce_pbac`: the view extends `BaseView`, not `AbstractHandler`.
- `datasource:write`, `datasource:create`, `datasource:manage`: no such actions are in use.
- A `dba` group or policy anywhere in `policies/`.
- A `wiki/` directory: documentation goes to `policies/HARDENING.md` and `CHANGES.rst`.

### Edit Sites (Blueprint Anchors)

Verified against: `b921b6c4`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/auth/group_gate.py` | CREATE | — | — | — |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `from ...auth import ResourceType` | `datasource.py:29` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `    async def put(self):` | `datasource.py:444` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `    async def delete(self):` | `datasource.py:583` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `    async def post(self):` | `datasource.py:669` | 1 |
| `policies/defaults.yaml` | MODIFY | `    enforcing: true` (last line, append after) | `defaults.yaml:37` | 1 |
| `policies/HARDENING.md` | MODIFY | `El listado de gestión es **todo-o-nada**` (line prefix) | `HARDENING.md:46` | 1 |
| `CHANGES.rst` | MODIFY | `Unreleased` | `CHANGES.rst:1` | 1 |
| `tests/auth/test_group_gate.py` | CREATE | — | — | — |
| `tests/datasources/test_datasource_view_write_gate.py` | CREATE | — | — | — |
| `tests/policies/test_default_policies_load.py` | MODIFY | `def test_defaults_admin_policy_grants_management_actions():` | `test_default_policies_load.py:130` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Use `functools.wraps`; `@user_session()` re-wraps the methods after `allow_groups` and stays outermost.
- Normalize groups to lowercase, as `querysource/auth/slug_visibility.py:218-225` does.
- Import `allow_groups` from its module; do not add it to `querysource/auth/__init__.py`.

### Known Risks / Gotchas
- **`admin` loses write access.** The shipped PBAC policy lets `admin` write today. The request names only
  `superuser` and `dba`, so `admin` users get 403 after this change (§8).
- **Custom policy directories.** Deployments with their own policies do not receive the new `dba` policy. With PBAC on,
  their `dba` users stay blocked until it is added.
- **Clients without a user session.** Requests authorized only by IP, host or User-Agent get 401 on writes. Automation
  must use an account in one of the two groups.
- **Existing issues seen during research, not fixed here**: `get_datasource` interpolates the name into SQL
  (`querysource/interfaces/connections.py:341`), and the PUT and POST error responses include the attributes, credentials
  among them (`datasource.py:520,529,788,796`).

### External Dependencies
None new.

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec.
- **Module dependency graph**: M2 → M1 (imports `allow_groups`). M3 has no code dependency and can run alongside M1.
  `test_dba_with_shipped_policy` needs M2 and M3.
- **Shared files**: none between modules.
- **Exclusive resources**: none; no Cython or Rust rebuild, lockfile change or migration.
- **Cross-feature dependencies**: none.

---

## Consequences

Decision audit not configured in this repository.

---

## 8. Open Questions

- [x] Which operations are restricted? — *Resolved by Jesus Lara, 2026-12-24*: PUT, POST and DELETE.
- [x] How does the group gate coexist with PBAC? — *Resolved by Jesus Lara, 2026-12-24*: the decorator always applies, the PBAC check stays, and a `dba` policy is added to `policies/defaults.yaml`.
- [ ] Should `admin` keep write access? The spec removes it, following the literal request. — *Owner: Jesus Lara*
- [ ] Do raw SQL and MultiQuery destinations that can target `public.datasources` need their own guard, or a database-level grant? — *Owner: Jesus Lara (follow-up, not blocking)*

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document for this feature)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none`. The repository has no `wiki/` tree. The documentation is `policies/HARDENING.md` and `CHANGES.rst` (Module 3).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-24 | Jesus Lara | Initial draft |
