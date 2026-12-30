# TASK-1029: Report a definition-store outage as 503, not as a missing slug

**Feature**: FEAT-197 — Report a definition-store outage as an outage, not as a missing query
**Spec**: `sdd/specs/interfaces-connections-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:32eebd7c0779`

---

## Context

Implements spec §3 Module 1. `get_query_slug` and the MultiQuery dry run read every `TenantError` as "not found", including
`tenant_store_unavailable` (503). TASK-1025 (FEAT-188) is blocked until both tell the two apart.

## Scope

**Ladder**: R6 · reuses `Connection.get_query_slug` (`querysource/interfaces/connections.py:593`) · est. 15 LOC

- In `get_query_slug`, retry a 503 `TenantError` like a `DriverError`, then re-raise it unchanged.
- In `QueryHandler.test_slug`, report `exists: null` for a 503 child and make `works` false.
- Document the dry-run value and add the tests.

**NOT in scope**: `querysource/repositories/definitions.py` (TASK-1025); any other caller of `DefinitionRepository.get`; `ProviderError`
handling; the `except` branches of `QueryHandler.query`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/interfaces/connections.py` | MODIFY | retry and re-raise the 503 |
| `querysource/handlers/multi.py` | MODIFY | `exists` and `works` in the dry run |
| `docs/PER_TENANT_QUERIES.md` | MODIFY | meaning of `exists: null` |
| `tests/tenants/test_tenant_bootstrap_lookup.py` | MODIFY | lookup and MultiQS tests |
| `tests/tenants/test_multi_handler_definition.py` | MODIFY | dry-run test |

## Codebase Contract (Anti-Hallucination)

Verified at `4c182770` (origin/dev), Python 3.11.

### Verified Imports
```python
from ..tenant_errors import TenantError            # local import inside get_query_slug; module-level in handlers/multi.py:48
from querysource.queries.multi import MultiQS      # tests
from querysource.exceptions import QueryException, SlugNotFound
from asyncdb.exceptions import DriverError
```

### Existing Signatures to Use
```python
# querysource/interfaces/connections.py:593
async def get_query_slug(self, slug, evt=None, max_retries=3, *, tenant=None) -> BaseModel
# querysource/tenant_errors.py:22 — TenantError(message, *, error_code, details=None); .code is OWNERSHIP_STATUS[error_code]
# querysource/queries/multi/__init__.py:710-718 — awaits get_slug; with self._principal set, collapses SlugNotFound and the two 404
#   codes into QueryAccessDenied and re-raises anything else
# tests/tenants/test_tenant_bootstrap_lookup.py — _tenant_store(), and the FakeRepo pattern set on conn.get_definition_repository
# tests/tenants/test_multi_handler_definition.py — _FakeRepo, _FakeRegistry, _loaded(), _make_handler(), _make_request()
# tests/multi/test_multiqs_principal.py — how a MultiQS with a principal is built
```

### Does NOT Exist
- ~~`TenantError(code=503)`~~ — pass `error_code="tenant_store_unavailable"`.
- ~~`TenantError.is_unavailable`~~ or a separate outage exception — compare `ex.code` with 503.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/interfaces/connections.py", "action": "MODIFY"},
    {"path": "querysource/handlers/multi.py", "action": "MODIFY"},
    {"path": "docs/PER_TENANT_QUERIES.md", "action": "MODIFY"},
    {"path": "tests/tenants/test_tenant_bootstrap_lookup.py", "action": "MODIFY"},
    {"path": "tests/tenants/test_multi_handler_definition.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/interfaces/connections.py#Connection.get_query_slug",
    "sym:querysource/handlers/multi.py#QueryHandler.test_slug"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Merge the `TenantError` and `DriverError` branches of `get_query_slug` — *why*: one backoff loop, no copy.
2. Change both conditions in `test_slug` — *why*: `works` accepts `exists: null`, so changing `exists` alone would report an unreadable
   child as working.
3. Add the documentation sentence and the tests.

### `querysource/interfaces/connections.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'except TenantError as ex:' querysource/interfaces/connections.py)
# REPLACE both branches, from `except TenantError as ex:` (line 633) up to but not including `except ValidationError as ex:` (line 654)
            except (TenantError, DriverError) as ex:
                if isinstance(ex, TenantError) and ex.code != 503:
                    # Owner resolution/lookup failure (unknown tenant, missing
                    # slug): an expected 404-style condition for this
                    # compatibility layer, never a fallback query.
                    raise SlugNotFound(
                        f'Slug not Found {slug!s}' if ex.error_code == "query_not_found"
                        else str(ex)
                    ) from None
                if attempt < max_retries - 1:
                    # Exponential backoff with jitter
                    delay = (2 ** attempt) + random.uniform(0, 1)
                    self.logger.warning(
                        f"Attempt {attempt + 1} failed, retrying in {delay:.2f} seconds..."
                    )
                    await asyncio.sleep(delay)
                    attempt += 1
                elif isinstance(ex, TenantError):
                    # A store outage is not a missing slug: callers answer 503.
                    raise
                else:
                    raise QueryException(
                        f"DB Error getting Slug: {ex} after {max_retries} attempts"
                    ) from ex
```
**Why**: the `TenantError` must come out unwrapped, because the handlers read `err.code` and `err.error_code`. Add a `Raises:` section to
the docstring for `SlugNotFound`, `TenantError` and `QueryException`.

### `querysource/handlers/multi.py` (MODIFY)
```python
# occurrences: 1 each (verified with grep -cF)
# REPLACE the line below `except TenantError as terr:` (line 582), `exists = False`:
                # 503: the store could not be read, so existence is unknown.
                exists = None if terr.code == 503 else False
# REPLACE `works = all(c['exists'] is not False and c['allowed'] is not False for c in children)` (line 605):
        works = all(
            c['exists'] is not False and c['allowed'] is not False and c['error'] is None
            for c in children
        )
```
**Why**: raw children have `exists: None` and `error: None`, so they still do not affect `works`.

### `docs/PER_TENANT_QUERIES.md` (MODIFY)
```markdown
<!-- occurrences: 1 — BEFORE the paragraph that starts "`conditions` / `query` are omitted when" (line 241), as its own paragraph -->
A slug child whose store could not be read has `"exists": null` and
`"error": "tenant_store_unavailable"`: its existence is unknown, and `works` is
`false`. A raw child also has `"exists": null`, but no `error`.
```

### `tests/tenants/test_tenant_bootstrap_lookup.py` (MODIFY)
```python
# Append. Replace the backoff sleep in every retry test, so that no test waits:
#   monkeypatch.setattr("querysource.interfaces.connections.random.uniform", lambda a, b: 0) does NOT remove the delay;
#   patch `asyncio.sleep` with an AsyncMock and assert its await count instead.
class _ScriptedRepo:
    """Raise or return each scripted outcome in turn, repeating the last one."""

    def __init__(self, *outcomes) -> None:
        self.registry = type("R", (), {"resolve": staticmethod(lambda tenant: _tenant_store())})()
        self.outcomes = outcomes
        self.reads = 0

    async def get(self, ident):
        outcome = self.outcomes[min(self.reads, len(self.outcomes) - 1)]
        self.reads += 1
        if isinstance(outcome, Exception):
            raise outcome
        return LoadedDefinition(identity=ident, runtime=outcome, revision="rev1")

# FILL IN: test_store_outage_is_retried_then_raised — bounded by AC1: `excinfo.value is outage`, reads == max_retries.
# FILL IN: test_store_outage_recovers_on_retry — bounded by AC2: reads == 2.
# FILL IN: test_not_found_is_not_retried, parametrized over query_not_found and tenant_not_available — bounded by AC3: reads == 1.
# FILL IN: test_store_outage_reaches_multiqs_caller, parametrized without and with a principal — bounded by AC5. Set
#   get_definition_repository on the MultiQS and keep the real get_slug; build the principal and allow the parent slug as
#   tests/multi/test_multiqs_principal.py does.
```

### `tests/tenants/test_multi_handler_definition.py` (MODIFY)
```python
# FILL IN: test_multi_dry_run_store_outage_is_unknown — a repo whose get() raises tenant_store_unavailable for child_a only.
#   Bounded by AC6: child a has exists None and that error; child b exists True; works False; status 200.
```

### FILL IN checklist
- [ ] four lookup and MultiQS tests
- [ ] dry-run test

## Acceptance Criteria

- [ ] AC1 to AC7 of the spec hold, each covered by a test (AC4 by the existing `test_connection_retry_and_cross_loop_cleanup`).
- [ ] The new outage tests fail on the unmodified source: state how this was checked in the Completion Note.
- [ ] `ruff check` reports nothing new on the changed files.

## Validation Commands

- `pytest tests/tenants/test_tenant_bootstrap_lookup.py -q`
- `pytest tests/tenants/test_multi_handler_definition.py -q`
- `pytest tests/tenants/test_tenant_multi_dispatch.py -q`
- `pytest tests/multi/test_multiqs_principal.py -q`

## Completion Note

**BLOCKED, not merged (2026-12-30).** Implemented and reviewed; the engine rejected it with `validation_failed`.

- Attempt: `24b9b2fa57ec4e8c8e3d5db55e5b175e` (native sonnet), execution `9cbb0df6-7e2e-4aef-a91d-dfc764362f63`.
- Work: branch `feat-FEAT-197-interfaces-connections-fixes--TASK-1029-a1-9cbb0df67e2e4aefa91ddfc764362f63`, all five declared files.
- Recovery: decision `adopt`, transfer verified. No code corrections from review.
- Failure: `tests/tenants/test_tenant_bootstrap_lookup.py::test_startup_order_before_scheduler`
  :: command=pytest (Validation Contract, task tier) :: prerequisite=writable `BASE_DIR/templates/.compiled` in the primary checkout.
  Task tier: 39 passed, 1 failed. The unmodified feature worktree fails the same way (41 passed, 1 failed).
  Tracked as `issue:975267e7e3ab`.
- Red on unmodified source: the coder saw `test_store_outage_is_retried_then_raised` and `test_store_outage_recovers_on_retry`
  fail before the fix. Not checked for the MultiQS and dry-run outage tests.
- Lint: the engine pass was not performed (`black` not found at `/home/jesuslara/.local/bin/black`). The coder reported
  `ruff check` clean on the four Python files.
- Reuse Assessment: 503 lookup and dry run; `get_slug` delegates to `get_query_slug`, `MultiQS.query` passes a
  non-collapsed `TenantError` through. Decision: R6, existing backoff loop and two dry-run conditions, no new symbols.
  Close: unchecked red state above; residual risk: a request during an outage waits through the retries before its 503.
