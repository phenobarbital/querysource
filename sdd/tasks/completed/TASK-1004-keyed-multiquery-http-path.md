# TASK-1004: Open the service route to keyed stored MultiQuery

**Feature**: FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC
**Spec**: `sdd/specs/apikeys-scoped-multiquery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-1003
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, the wiring half (spec §2 steps 3, 4d and 5). After TASK-1003 the key decision
exists but nothing calls it and `TenantQueryHandler.query` still answers 403 to every keyed stored
MultiQuery. This task removes that gate and, **in the same commit**, makes every keyed run pass:
the body allowlist, `_authorize_key`, the existing key-aware preflights and the owner ceiling.

---

## Scope

**Ladder**: R7 · reuses `QueryHandler._authorize_pipeline` (`querysource/handlers/multi.py:223`), `principal_from_session` (`querysource/semantic/governance.py:17`), `MultiQS(keyed_body_validator=, principal=)` (TASK-1002) · est. 120 LOC shared with TASK-1003

- In `QueryHandler.query`: for a keyed stored slug, parse and type-check the JSON body, extract the
  four format options, build the validator, resolve the owner principal, and construct `MultiQS`
  with `query=None`, `conditions=<per-child conditions>`, `principal=` and `keyed_body_validator=`.
- Answer 404 when `QueryAccessDenied` reaches the handler on the keyed path.
- In `_authorize_pipeline`: call `_authorize_key` first for keyed requests.
- In `querysource/handlers/tenant.py`: remove the two-line prohibition; update the `service_query` docstring.
- Replace `test_key_cannot_dispatch_stored_multi`; add the integration tests of spec §4.

**NOT in scope**: the decision logic of `_authorize_key` (TASK-1003); `MultiQS` internals
(TASK-1002); audit fields (TASK-1005); v2/v3 routes, inline MultiQuery, the executor and other
tenants' routes, which stay closed to keys.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/multi.py` | MODIFY | keyed body path in `query()`, `_authorize_pipeline` runs the key decision |
| `querysource/handlers/tenant.py` | MODIFY | remove the keyed stored-multi 403; docstring |
| `tests/auth/test_service_apikey.py` | MODIFY | replace the stored-multi test |
| `tests/auth/test_apikey_multiquery.py` | MODIFY | route-level integration tests |

---

## Codebase Contract (Anti-Hallucination)

> Test layout: QuerySource is a single package; tests live in `tests/` at the repo root. The
> `packages/<dist>/tests/` rule in `AGENTS.md` describes another repository and does not apply here.

> Verified against `7a770724` (dev, 2026-12-29). Line numbers in `querysource/handlers/multi.py`
> are from before TASK-1002 and TASK-1003; locate edits by anchor text.

### Verified Imports
```python
from ..exceptions import (DataNotFound, DriverError, OutputError, ParserError, QueryException,
                          SlugNotFound, UserFilterDenied)            # verified: querysource/handlers/multi.py:13-21 (add QueryAccessDenied)
from querysource.exceptions import QueryAccessDenied                 # verified: querysource/exceptions.py:61 (QueryException subclass, code 404)
from ..queries.multi import RESERVED_CONDITION_KEYS                  # verified: querysource/queries/multi/__init__.py:74
from ..semantic.governance import principal_from_session             # verified: querysource/semantic/governance.py:17
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY   # already imported in multi.py by TASK-1003; in tenant.py at :12
from querysource.handlers.service import QueryService                # verified: tests/auth/test_service_apikey.py:16
from querysource.tenants import TenantRegistry                       # verified: tests/auth/test_service_apikey.py:18
from navigator_auth.backends import APIKeyAuth                       # verified: tests/auth/test_service_apikey.py:14
```

### Existing Signatures to Use
```python
# querysource/handlers/multi.py
class QueryHandler(AbstractHandler):
    async def _authorize_key(self, request, queries, files, sources, options) -> None:        # TASK-1003
    async def _authorize_pipeline(self, request, queries, files, sources, options) -> None:   # TASK-1002 widened it
    async def query(self, request: web.Request) -> web.StreamResponse:                          # line 423
        # 436-449  options = await self.json_data(request); (TypeError, ValueError) -> options = {}; None -> {}
        # 450      self.no_return: bool = options.pop('no_return', False)
        # 462-465  slug request: _queries = {}; _files = {}; data = options   <- conditions and query are ONE dict
        # 489-511  pops _csv_options / _output_options / _graph_options from options into writer_options
        # 571-582  qs = MultiQS(slug=slug, queries=_queries, files=_files, query=options, conditions=data,
        #              user_session=_user_session, identity_context=..., tenant=_tenant,
        #              definition=request.get('qs_definition'),
        #              authorize=functools.partial(self._authorize_pipeline, request) if slug else None)
        # 584      result, options = await qs.query()
        # 585      except web.HTTPException: raise        <- first handler of that try; 2 occurrences in the file (585, 855)
        # 704      except (QueryException, DriverError) as qe:   <- would turn QueryAccessDenied into a generic error

# querysource/queries/multi/__init__.py
RESERVED_CONDITION_KEYS: frozenset[str]        # line 74: slug, tenant, query, driver, datasource, remote, worker, hook keys
class MultiQS(BaseQuery):
    def __init__(self, slug=None, queries=None, files=None, query=None, conditions=None, request=None, ..., *,
                 tenant=None, definition=None, principal=None, identity_context=None,
                 keyed_body_validator=None, authorize=None, **kwargs)        # TASK-1002
    # MultiQS(query=<dict>) pops "queries"/"files"/"sources" from the passed dict (:296-300): never pass the body there

# querysource/semantic/governance.py
def principal_from_session(session: Any | None) -> QSPrincipal | None:        # line 17; None when claims lack user_id

# querysource/handlers/tenant.py
class TenantQueryHandler(AbstractHandler):
    @allow_apikeys()
    async def service_query(self, request) -> web.StreamResponse:              # line 277
        # 278  """Allow verified API keys only for single stored queries in the default store."""
    async def query(self, request) -> web.StreamResponse:                      # line 307
        # 325  if is_multi:
        # 326      if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
        # 327          raise web.HTTPForbidden()                <- `raise web.HTTPForbidden()` occurs twice (292, 327)
        # 328      from .multi import QueryHandler
        # 330      return await QueryHandler().query(request)

# tests/auth/test_service_apikey.py
#   37   async def service(tmp_path, monkeypatch) -> AsyncIterator[SimpleNamespace]:   fixture; backend.authorize is an AsyncMock
#   121  async def test_key_cannot_dispatch_stored_multi(service: SimpleNamespace) -> None:
```

### Does NOT Exist
- ~~a keyed branch in `QueryHandler.query`~~ — this task adds it
- ~~`MultiQS(request=…, principal=…)`~~ — raises `ValueError`; `QueryHandler.query` passes no `request=`
- ~~`backend.authorize` setting `request[AUTH_API_KEY_IDENTITY_KEY]` in the tests~~ — it is an `AsyncMock`; the
  fixture must set it through a `side_effect` (spec §4 Test Data / Fixtures)
- ~~`self.json_data` raising a 400 by itself~~ — the current code swallows `TypeError`/`ValueError` into `{}`
- ~~keys on v2/v3 or inline routes~~ — only `service_query` carries `@allow_apikeys()`; do not add the marker elsewhere
- ~~`_reject_reserved_conditions` returning a 400~~ — it raises `DriverError`; the keyed validator checks
  `RESERVED_CONDITION_KEYS` itself and raises `web.HTTPBadRequest`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/handlers/multi.py", "action": "MODIFY"},
    {"path": "querysource/handlers/tenant.py", "action": "MODIFY"},
    {"path": "tests/auth/test_service_apikey.py", "action": "MODIFY"},
    {"path": "tests/auth/test_apikey_multiquery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/handlers/multi.py#QueryHandler.query",
    "sym:querysource/handlers/multi.py#QueryHandler._authorize_pipeline",
    "sym:querysource/handlers/multi.py#QueryHandler._authorize_key",
    "sym:querysource/handlers/tenant.py#TenantQueryHandler.query",
    "sym:querysource/handlers/tenant.py#TenantQueryHandler.service_query",
    "sym:querysource/semantic/governance.py#principal_from_session",
    "sym:querysource/queries/multi/__init__.py#MultiQS.__init__"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **One commit** removes the tenant gate and adds the keyed path. Never commit the gate removal alone.
- Session and bearer requests must take exactly today's code path: no validator, no principal, no
  `_authorize_key` (AC 10). Decide "keyed" once: `slug` is set and
  `request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY`.
- Keyed body rules (spec §2 step 3, AC 7): absent body = empty; a supplied body must be a JSON
  object; invalid JSON answers 400; `_csv_options`, `_output_options`, `_graph_options` and
  `no_return` are format options; `queries`, `files`, `sources`, `Output` are refused as top-level
  keys even when a pipeline uses one as an alias; every other key must be a child alias whose value
  is an object with no `RESERVED_CONDITION_KEYS` key. The validator discards nothing: an unexpected
  key is a 400.
- Status order: 400 (body) before 403 (key evidence, unsupported component) before 404 (denials).
- No message to the client names a policy, a step configuration or the key.

### References in Codebase
- `tests/auth/test_service_apikey.py:37-74` — fixture to extend for keyed multi runs
- `tests/handlers/test_multiquery_stored_preflight.py` — how stored children are replaced by fakes (`v3.started`)

---

## Implementation Blueprint

### Steps (in order)
1. Add the keyed body branch at the top of `QueryHandler.query` — *why*: the body must be type-checked
   before the existing code mutates it (`options.pop('no_return', ...)`).
2. Change the `MultiQS(...)` construction for the keyed case — *why*: conditions must not travel as
   `query=`, which pops dispatch keys from the body.
3. Add the `QueryAccessDenied` handler — *why*: a child-time or owner denial must answer 404, not
   the generic error of the `(QueryException, DriverError)` branch.
4. Call `_authorize_key` from `_authorize_pipeline` — *why*: this is the moment the decision becomes live.
5. Remove the tenant gate and update the docstring — *why*: last, so the route opens only with
   every check in place.
6. Replace and add the tests.

### `querysource/handlers/multi.py` (MODIFY)
```python
# Imports: add QueryAccessDenied to the `from ..exceptions import (` tuple (occurrences: 1, line 13);
# extend the `from ..queries.multi import (...)` tuple (written by TASK-1003) with RESERVED_CONDITION_KEYS;
# add below the auth imports:
from ..semantic.governance import principal_from_session

# occurrences: 1 (verified: grep -c '            options = await self.json_data(request)' querysource/handlers/multi.py)
# The body-parsing block of query() (verified: querysource/handlers/multi.py:436-450):
        keyed = bool(slug) and request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY
        keyed_conditions: dict = {}
        # FILL IN: keyed parse — when keyed: read the body so that invalid JSON and a non-object body raise
        #          web.HTTPBadRequest (do not reuse the swallowing try/except); absent body = {};
        #          reject top-level "queries"/"files"/"sources"/"Output" with 400; then let the existing
        #          format-option code below pop its four keys from `options` — bounded by spec §2 step 3, AC 7
        # FILL IN: after the format options are popped (line 511), when keyed: keyed_conditions = options
        #          (what remains is per-child conditions only) — bounded by AC 7

        def _validate_keyed_body(children: Mapping[str, Any]) -> None:
            """Refuse keyed conditions that do not target a loaded child alias."""
            # FILL IN: every key of keyed_conditions must be in `children` and map to a dict with no key in
            #          RESERVED_CONDITION_KEYS; otherwise raise web.HTTPBadRequest — bounded by AC 7

        principal = None
        if keyed:
            principal = principal_from_session(request.get("user_session"))
            if principal is None:
                raise web.HTTPForbidden()

# occurrences: 1 each (verified: grep -c '            query=options,' / '            conditions=data,' querysource/handlers/multi.py)
# In the MultiQS(...) call (verified: querysource/handlers/multi.py:571-582) REPLACE those two lines with:
            query=None if keyed else options,
            conditions=keyed_conditions if keyed else data,
            principal=principal,
            keyed_body_validator=_validate_keyed_body if keyed else None,

# occurrences: 2 (verified: grep -c '        except web.HTTPException:' querysource/handlers/multi.py -> lines 585, 855)
# FILL IN: disambiguate — the target is the handler directly below `result, options = await qs.query()`
#          (line 584), whose body is the comment "A PBAC denial from _authorize_pipeline keeps its own
#          status (404)." Insert AFTER that two-line handler:
        except QueryAccessDenied as denied:
            if not keyed:
                raise
            raise web.HTTPNotFound() from denied

# occurrences: 1 (verified: grep -c 'async def _authorize_pipeline(' querysource/handlers/multi.py)
# In _authorize_pipeline, insert as the FIRST statement after the docstring:
        if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
            await self._authorize_key(request, queries, files, sources, options)
# and update the docstring summary to: "Run the key decision for API keys, then the existing request-aware preflights."
# and add to Raises: "web.HTTPForbidden: For a keyed request with unsafe or inconclusive evidence."
```
**Why this shape**: `keyed` is computed once and every keyed-only line is guarded by it, so a
session request executes the same statements as before (AC 10). The validator is a closure because
`MultiQS` calls it later with the loaded aliases, which the handler does not know yet. The
`if not keyed: raise` keeps today's handling of `QueryAccessDenied` for non-keyed callers.
`Mapping` and `Any` need `from collections.abc import Mapping` / `from typing import Any` if the
module does not import them yet — check before adding.

### `querysource/handlers/tenant.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:' querysource/handlers/tenant.py)
# DELETE that line (verified: querysource/handlers/tenant.py:326) and the `raise web.HTTPForbidden()` directly
# below it (line 327). `raise web.HTTPForbidden()` occurs twice in the file (292, 327): delete ONLY the one at 327,
# inside `if is_multi:`. Line 292 (PBAC not operative) must stay.

# occurrences: 1 (verified: grep -c 'Allow verified API keys only for single stored queries in the default store.' querysource/handlers/tenant.py)
# REPLACE the docstring (verified: querysource/handlers/tenant.py:278) with:
        """Allow verified API keys for stored queries of the default store; MultiQuery needs explicit grants."""
```
**Why**: the gate is replaced by the checks in `QueryHandler`. If `AUTH_MECHANISM_KEY` /
`AUTH_MECHANISM_APIKEY` are still used at line 279, keep the import at line 12 unchanged.

### `tests/auth/test_service_apikey.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_key_cannot_dispatch_stored_multi(service: SimpleNamespace) -> None:' tests/auth/test_service_apikey.py)
# REPLACE that test (verified: tests/auth/test_service_apikey.py:120-126) with:
@pytest.mark.asyncio
async def test_key_without_grant_cannot_run_stored_multi(service: SimpleNamespace) -> None:
    """A stored pipeline stays closed to a key that no grant names."""
    service.definition.runtime.provider = "multi"
    # FILL IN: set runtime.query_raw to a JSON multi payload; assert the response is 403 or 404 per the
    #          loaded policies of this fixture (no apikeys.yaml here -> 403), that service.source is not
    #          awaited and the audit status is "ERROR" — bounded by AC 1, AC 8
```
**Why**: this fixture loads no default deny, so it also covers "missing default deny refuses" (AC 8).
Every other test in the file must pass untouched (AC 11).

### `tests/auth/test_apikey_multiquery.py` (MODIFY)
```python
# Append at the end of the file (reuse the helpers of TASK-1001 and TASK-1003):
# FILL IN: a `keyed` pytest_asyncio fixture built like tests/auth/test_service_apikey.py:37 — production
#          routes, real evaluator with shipped defaults.yaml + apikeys.yaml + a grants file, stored pipeline
#          SimpleNamespace(runtime=SimpleNamespace(provider="multi", query_raw=<json>)), children replaced by
#          fakes recording what started, and backend.authorize with a side_effect that sets
#          request[conf.AUTH_API_KEY_IDENTITY_KEY] = (7, _DEVICE) — bounded by spec §4 Test Data / Fixtures
# FILL IN: test_granted_key_runs_stored_multi (GET and POST -> 200, MultiQS built with a principal)      AC 2
# FILL IN: test_body_key_outside_children_is_400 / test_invalid_body_precedes_owner_preflight             AC 7
# FILL IN: test_secondary_capability_requires_device_pin                                                  AC 4
# FILL IN: test_keyed_raw_and_remote_are_refused (403 before any child starts)                            AC 4
# FILL IN: test_keyed_child_denial_returns_404 (real join path; no transform or output runs)              AC 3
# FILL IN: test_key_specific_deny_on_child_applies / test_owner_ceiling_applies                           AC 6
# FILL IN: test_session_caller_skips_key_decision (no _authorize_key call, no principal passed)           AC 10
```

### FILL IN checklist
- [ ] `multi.py::query` keyed parse — 400 rules; bounded by spec §2 step 3, AC 7
- [ ] `multi.py::query` `keyed_conditions` assignment — bounded by AC 7
- [ ] `multi.py::query::_validate_keyed_body` — bounded by AC 7
- [ ] `multi.py::query` second `except web.HTTPException` — disambiguated by its surrounding lines
- [ ] `test_service_apikey.py::test_key_without_grant_cannot_run_stored_multi` — bounded by AC 1, AC 8
- [ ] `test_apikey_multiquery.py` fixture and nine tests — bounded by spec §4 Integration Tests

---

## Acceptance Criteria

- [ ] A key with a device-pinned `slug:multi_execute` grant gets 200 on GET and POST for a read-only stored MultiQuery (AC 2)
- [ ] A key without a grant runs nothing, even with a superuser owner (AC 1)
- [ ] Invalid keyed bodies answer 400 before any owner check (AC 7)
- [ ] Raw and remote children answer 403 before dispatch, even when granted (AC 4)
- [ ] A child-time `QueryAccessDenied` answers 404 and no transform or output runs (AC 3)
- [ ] Session and bearer requests behave as before (AC 10); single-slug keyed tests pass untouched (AC 11)
- [ ] The gate removal and the keyed path are in one commit
- [ ] `ruff check` passes on the four files

---

## Validation Commands

- `pytest tests/auth/test_apikey_multiquery.py -q`
- `pytest tests/auth/test_service_apikey.py -q`
- `pytest tests/handlers/test_multiquery_stored_preflight.py -q`
- `pytest tests/handlers/test_multiquery_pbac_smoke.py -q`
- `pytest tests/tenants/test_tenant_policy_preflight.py -q`

---

## Test Specification

See the two test blocks above. No database, network or worker is used; children are fakes.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug apikeys-scoped-multiquery --feature-id FEAT-189`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/apikeys-scoped-multiquery.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - Earlier tasks of this feature move line numbers: locate every edit by its anchor text
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/apikeys-scoped-multiquery.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `FILL IN` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-1004 apikeys-scoped-multiquery verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-1004
- Feature: apikeys-scoped-multiquery
- Implementation SHA: 37c839e846827fbee7a101960cf99791966a349c
- Closed at (UTC): 2026-12-29T02:45:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol (empty), then sonnet · Backend: codex, native · Model: gpt-6.2-sol, sonnet · Attempts: 2 · Duration: 39s (attempt 1; attempt 2 n/a) · Tokens: n/a |
