# TASK-992: Wire OData routes, middlewares, audit and package data

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-988, TASK-991
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 10 (AC7–AC10). Registers the four routes and the two OData middlewares only when `ODATA_ENABLED`, makes the usage audit report the resolved slug, and ships the grammar file in the wheel.

---

## Scope

- Export `ODataService` from `querysource/handlers/__init__.py`.
- In `QuerySource.setup`, when `ODATA_ENABLED`: call `validate_odata_settings()`, register `/odata`, `/odata/`, `/odata/$metadata` (before the dynamic route), `/odata/{entity_set}/$count` and `/odata/{entity_set}`.
- Insert, at index 0 of `app.middlewares`, one `query_middleware({odata.entity_set: "odata"})` and immediately inside it `odata_challenge_middleware`. The existing middleware map is unchanged.
- In `query_middleware.observe`: for operation `odata` skip the key gate (Module 7 and navigator-auth own it) and, in `finally`, use `_identifier(request.get("qs_odata_slug"))` as the slug.
- Add `"querysource.odata" = ["*.lark"]` to `[tool.setuptools.package-data]`.
- Tests: `test_odata_routes_registered` (`tests/test_route_registration.py`), OData audit cases in `tests/test_query_log.py`, and real-middleware tests in `tests/handlers/test_odata_wiring.py`: `test_odata_challenge_runs_before_auth`, `test_odata_apikey_header_real_middleware`, `test_odata_usage_outcomes`.

**NOT in scope**: settings (TASK-982), handler logic (TASK-991), documentation (TASK-993).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/__init__.py` | MODIFY | Export ODataService |
| `querysource/services.py` | MODIFY | Routes and middlewares |
| `querysource/queries/query_log.py` | MODIFY | OData operation: late slug, no key gate |
| `pyproject.toml` | MODIFY | Package data for the grammar |
| `tests/test_route_registration.py` | MODIFY | Route registration tests |
| `tests/test_query_log.py` | MODIFY | Audit tests for operation odata |
| `tests/handlers/test_odata_wiring.py` | CREATE | Real-middleware integration tests |
| `tests/auth/test_service_apikey.py` | MODIFY | Stub templating so the app builds without disk writes |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from querysource.handlers.odata import ODataService                    # TASK-991
from querysource.odata.credentials import odata_challenge_middleware   # TASK-988
from querysource.conf import ODATA_ENABLED, validate_odata_settings    # TASK-982
from querysource.queries.query_log import query_middleware             # verified: querysource/services.py:57
```

### Existing Signatures to Use
```python
# querysource/services.py
from .handlers import (                                   # line 23 (QSUrlService listed at line 25)
def setup(self, app)                                      # line 139
        qsurl = QSUrlService()                            # line 204
        r = self.app.router.add_get('/api/v1/services/qsurl/{path:.*}', qsurl.query, allow_head=False)   # line 205
        routes.append(r)                                  # line 206
        self.app.middlewares.append(query_middleware({    # line 458 ... closes at line 469 with `}))`
            qsurl.query: "qsurl",                         # line 465
# tenant catch-all routes are registered later (lines 396-456): /odata routes must be added near line 204

# querysource/queries/query_log.py
def query_middleware(operations: Mapping[Handler, str]) -> Callable[...]:        # line 90
    async def observe(request, handler):                                         # line 94
        endpoint = request.match_info.handler ; operation = operations.get(endpoint)   # 96-97
        slug = _identifier(request.match_info.get("slug", "").split(":", 1)[0])  # line 100
        keys = request.headers.getall("X-API-KEY", [])                           # line 107
        if "apikey" in request.query or (keys and not getattr(endpoint, "__allow_apikeys__", False)): raise web.HTTPForbidden()  # 108-109
        if keys and (len(keys) != 1 or not keys[0].strip()): raise web.HTTPUnauthorized()   # 110-111
        await _finish(request, operation, slug, status, monotonic() - started)   # line 123
# _identifier(value) returns "-" for an empty or unsafe value (defined above line 57 — read it)

# querysource/handlers/__init__.py
from .qsurl import QSUrlService            # line 11 ; __all__ tuple at lines 18-30, alphabetical
# pyproject.toml
"querysource.qsurl" = ["*.so", "*.pyd", "*.lark"]      # line 232
```

### Does NOT Exist
- ~~an `/odata` route or OData middleware today~~ — added here
- ~~a second audit function~~ — reuse `query_middleware` and `_finish`
- ~~slug resolution inside the middleware~~ — the audit only reads `request["qs_odata_slug"]` set by the handler; `-` when absent
- ~~usage events for discovery, metadata or count~~ — only `entity_set` is in the OData map

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/services.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/query_log.py",
      "action": "MODIFY"
    },
    {
      "path": "pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_route_registration.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_query_log.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_odata_wiring.py",
      "action": "CREATE"
    },
    {
      "path": "tests/auth/test_service_apikey.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/queries/query_log.py#query_middleware",
    "sym:querysource/handlers/qsurl.py#QSUrlService"
  ]
}
```

---

## Implementation Notes

- `request.match_info.handler` for a bound method: the map key must be the same bound method object registered on the router (as the existing map does with `qsurl.query`).
- Middleware order is the risk: the real-middleware test must build the application the way the host does and assert that an unauthenticated `/odata/` request gets the `authorization_uri` challenge, not navigator-auth's.
- With `ODATA_ENABLED` false nothing is registered and `validate_odata_settings` is not called (AC10).
- Editing `pyproject.toml` makes this task exclusive; do not reinstall the environment from the worktree.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Export the handler — *why*: `services.py` imports handlers from the package.
2. Register routes after the qsurl route — *why*: before the tenant catch-all, and the literal `$metadata` before the dynamic segment.
3. Insert the two middlewares at index 0 in the right nesting — *why*: audit outermost, challenge before authentication.
4. Change `observe` for the `odata` operation — *why*: the slug is known only after authorisation.
5. Add the package-data line.

### `querysource/handlers/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^from .qsurl import QSUrlService' querysource/handlers/__init__.py)
# BEFORE — insert above `from .qsurl import QSUrlService` (verified: querysource/handlers/__init__.py:11)
from .odata import ODataService

# occurrences: 1 (verified: grep -c "    'QSUrlService'," querysource/handlers/__init__.py)
# BEFORE — insert above `    'QSUrlService',` (verified: querysource/handlers/__init__.py:20)
    'ODataService',
```
**Why**: Alphabetical order of the existing file.

### `querysource/services.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    QSUrlService,' querysource/services.py — line 25)
# BEFORE — insert above `    QSUrlService,` in the `from .handlers import (` block
    ODataService,
# FILL IN: add ODATA_ENABLED and validate_odata_settings to the existing `from .conf import` statement
# (locate it with grep -n "^from .conf import" querysource/services.py) and import
# odata_challenge_middleware from .odata.credentials next to the other local imports.

# occurrences: 1 (verified: grep -c 'qsurl = QSUrlService()' querysource/services.py)
# AFTER — insert below the `routes.append(r)` that follows the qsurl route (verified: querysource/services.py:204-206)
        ## OData v4 for Power BI (FEAT-188); the literal $metadata route goes before the dynamic one.
        odata = None
        if ODATA_ENABLED:
            validate_odata_settings()
            odata = ODataService()
            for path, handler in (
                ('/odata', odata.service_document),
                ('/odata/', odata.service_document),
                ('/odata/$metadata', odata.metadata),
                ('/odata/{entity_set}/$count', odata.count),
                ('/odata/{entity_set}', odata.entity_set),
            ):
                routes.append(self.app.router.add_get(path, handler, allow_head=False))

# occurrences: 1 (verified: grep -c 'self.app.middlewares.append(query_middleware({' querysource/services.py)
# AFTER — insert below the `}))` that closes that call (verified: querysource/services.py:458-469)
        if odata is not None:
            # Index 0 = outermost. Audit wraps the challenge, which runs before navigator-auth.
            self.app.middlewares.insert(0, odata_challenge_middleware)
            self.app.middlewares.insert(0, query_middleware({odata.entity_set: "odata"}))
```
**Why**: Two inserts at index 0 in this order leave `[audit, challenge, …existing]`. If the host application adds navigator-auth's middleware before `setup` runs with a mechanism other than this list, the real-middleware test will fail: fix the insertion point there, do not weaken the test.

### `querysource/queries/query_log.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'keys = request.headers.getall("X-API-KEY", \[\])' querysource/queries/query_log.py — line 107)
# REPLACE lines 107-111 (the two key-gate `if` statements and the `keys = …` line) WITH the same
# statements nested under:
            if operation != "odata":
                keys = request.headers.getall("X-API-KEY", [])
                if "apikey" in request.query or (keys and not getattr(endpoint, "__allow_apikeys__", False)):
                    raise web.HTTPForbidden()
                if keys and (len(keys) != 1 or not keys[0].strip()):
                    raise web.HTTPUnauthorized()

# occurrences: 1 (verified: grep -c 'await _finish(request, operation, slug, status, monotonic() - started)' querysource/queries/query_log.py — line 123)
# BEFORE — insert above that line, inside the inner `try:`
                if operation == "odata":
                    slug = _identifier(request.get("qs_odata_slug"))
```
**Why**: For `odata` the credential checks belong to the challenge middleware and navigator-auth; the audit only times and records. Every other operation keeps the gate byte for byte. Keep the comment lines 105-106 above the moved block.

### `pyproject.toml` (MODIFY)
```toml
# occurrences: 1 (verified: grep -c '"querysource.qsurl" = \["\*.so", "\*.pyd", "\*.lark"\]' pyproject.toml — line 232)
# AFTER — insert below that line
"querysource.odata" = ["*.lark"]
```
**Why**: Without it the wheel ships no grammar and `querysource.odata.parser` fails at import in an installed package.

### FILL IN checklist
- [ ] the two import edits in `services.py`
- [ ] test bodies in `tests/test_route_registration.py` (anchor `class TestRoutesRegisteredInApp:` at line 234 — re-count), `tests/test_query_log.py` (anchor `async def test_broken_audit_preserves_result() -> None:` at line 67 — re-count) and `tests/handlers/test_odata_wiring.py`

---

## Repository layout (orchestrator note)

QuerySource is a single package at `querysource/` with tests in `tests/`. The `packages/<dist>/` layout in
`AGENTS.md` belongs to another project (issue:165d26edfe5e); `.claude/rules/codebase-conventions.md` applies.
Do not stop for that difference.

---

## Review note (from TASK-991)

With the real navigator-auth middleware, verify that a Navigator bearer request carries the token owner in
`request["userdata"]`: `ODataService._check_bearer_owner` refuses (`401`) when it is missing. Add a real-middleware
test for a bearer caller and for a cookie caller.

---

## Correction: tests must not write templates to disk

`QuerySource.setup` builds `TemplateParser`, which writes `<BASE_DIR>/templates/.compiled`; that directory is
read-only in the coder sandbox. In every test that calls `setup` (`tests/test_route_registration.py`,
`tests/handlers/test_odata_wiring.py`, `tests/auth/test_service_apikey.py`) add
`monkeypatch.setattr(services, "TemplateParser", MagicMock())` before `setup`. Change nothing else in
`tests/auth/test_service_apikey.py` except the marker below. Keep the rest of the captured work.

The engine also re-runs every changed test file whole, skipping `integration` tests. So decorate exactly
`test_settings_do_not_reintroduce_troctoken_v1` and `test_shared_otlp_export_and_cleanup` with
`@pytest.mark.integration` (both depend on the local environment, issue:2088a0fdb6c9). Leave their bodies unchanged.

## Acceptance Criteria

- [ ] With `ODATA_ENABLED` true the five paths resolve to the four handlers and `/odata/$metadata` is not captured by the dynamic route.
- [ ] With it false no `/odata` route and no OData middleware exist, and existing route tests pass unchanged (AC10).
- [ ] Real navigator-auth middleware: unauthenticated `/odata/` → `401` with `authorization_uri`; `X-API-KEY` works on the three read routes; `?apikey=` → `403`.
- [ ] One `querysource.query.usage` event per entity request for success, 401, 403, 404, parse error, execution failure and cancellation, with operation `odata` and the authorised slug or `-`; none for discovery, metadata or count (AC9).
- [ ] No credential, raw URL or literal filter appears in the audit record.
- [ ] The key gate for every non-OData operation is unchanged: `tests/test_query_log.py` and `tests/auth/test_service_apikey.py` pass.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/test_route_registration.py -q`
- `pytest tests/test_query_log.py::test_usage_once tests/test_query_log.py::test_broken_audit_preserves_result tests/test_query_log.py::test_odata_usage_observes_late_slug tests/test_query_log.py::test_cache_status -q`
- `pytest tests/handlers/test_odata_wiring.py -q`
- `pytest tests/auth/test_service_apikey.py::test_key_uses_owner_and_no_session tests/auth/test_service_apikey.py::test_key_restrictions tests/auth/test_service_apikey.py::test_key_cannot_dispatch_stored_multi tests/auth/test_service_apikey.py::test_key_enforces_policy_before_lookup_and_output tests/auth/test_service_apikey.py::test_invalid_key_or_missing_identity tests/auth/test_service_apikey.py::test_cookie_and_anonymous_access tests/auth/test_service_apikey.py::test_key_requires_pbac -q`

Two tests are left out, with the owner's approval (2026-12-29, issue:2088a0fdb6c9): they also fail on the
owner's host and are unrelated to this task (`test_settings_do_not_reintroduce_troctoken_v1`,
`test_shared_otlp_export_and_cleanup`). Do not "fix" them; only the marker described below is allowed.

---

## Test Specification

```python
# tests/handlers/test_odata_wiring.py
# Pattern for a real navigator-auth pipeline: tests/auth/test_service_apikey.py — read it and build the
# application the same way, then add the OData routes through QuerySource.setup or the same statements.
import pytest

async def test_odata_challenge_runs_before_auth():
    ...  # FILL IN: GET /odata/ without credentials -> 401, WWW-Authenticate contains authorization_uri=

async def test_odata_apikey_header_real_middleware():
    ...  # FILL IN: X-API-KEY -> 200 on /odata/, /odata/$metadata, /odata/<Set>; ?apikey= -> 403

async def test_odata_usage_outcomes():
    ...  # FILL IN: one usage event per entity request for each outcome; slug "-" before authorisation
```

---

## Agent Instructions

1. Work in the FEAT-188 feature worktree
   (`parrot sdd worktree ensure --slug querysource-powerbi --feature-id FEAT-188`), never on `dev`.
2. Read the spec section named in Context. Check every `Depends-on` task is `done` in
   `sdd/tasks/index/querysource-powerbi.json`.
3. Re-verify the Codebase Contract before writing code; if something moved, fix the contract first.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands.
5. Stage only the files this task lists. Close with
   `parrot sdd task close TASK-992 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-992
- Feature: querysource-powerbi
- Implementation SHA: a87655f5135a8d8b8538a7efedb7bda18b246e40
- Closed at (UTC): 2026-12-29T18:16:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| excluded_tests | two environment-dependent tests marked integration, owner-approved, issue:2088a0fdb6c9 |
| merge_tier | 423 passed; only baseline red test_shared_otlp_export_and_cleanup |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 3 · Duration: 556s · Tokens: n/a |
