---
type: feature
base_branch: dev
projects: [querysource]
tags: [tenants, multiquery, error-handling]
docs:
  policy: none
  pages: []
---

# Feature Specification: Report a definition-store outage as an outage, not as a missing query

**Feature ID**: FEAT-197
**Date**: 2026-12-30
**Author**: sdd-fix (agent:sdd-fix:14d59de5) for Jesus Lara
**Status**: approved
**Target version**: 5.5.x

> Written by `/sdd-fix` from ledger issue `issue:32eebd7c0779` (group `fixgroup:90d960448a13`).

---

## 1. Motivation & Business Requirements

### Problem Statement

`TenantError` covers both "this query does not exist" (`query_not_found`, `tenant_not_available`: 404) and "the store cannot be read"
(`tenant_store_unavailable`: 503). Two callers treat every `TenantError` as the first kind:

- `Connection.get_query_slug` turns it into `SlugNotFound`, so an outage answers 404 and is not retried. For a keyed MultiQuery it then
  becomes `QueryAccessDenied`.
- The MultiQuery dry run (`QueryHandler.test_slug`) reports `exists: false` for the child, with the code only in `error`.

Few read paths raise the 503 today. TASK-1025 (FEAT-188, `issue:b43d466668c2`) will raise it from `DefinitionRepository._fetch_row`, which
feeds both callers, so it is blocked until they are fixed. Found by reading the code; not reproduced at runtime.

### Goals

- G1. A 503 `TenantError` leaves `get_query_slug` as itself, after the retries the method already gives to transient errors.
- G2. The dry run never says that a child is missing, or that the pipeline works, when the child could not be read.

### Non-Goals

- Raising the 503 from the repository: TASK-1025.
- Other callers of `DefinitionRepository.get`: TASK-1025 step 3 reviews them.
- The mapping of 404 codes to `SlugNotFound`, and the handling of `DriverError`, `ProviderError` and `ValidationError`: unchanged.

---

## 2. Architectural Design

### Overview

1. **Lookup.** In `get_query_slug`, a `TenantError` whose `code` is not 503 still raises `SlugNotFound`. One whose `code` is 503 uses the
   existing backoff loop with `DriverError`; when the attempts are spent the original `TenantError` is re-raised, not wrapped.
   `MultiQS.query` and the HTTP handlers already pass a 503 `TenantError` through and answer 503.
2. **Dry run.** For a 503 the child reports `exists: null` and `error: "tenant_store_unavailable"`. `works` is computed from
   `exists is not False`, which `null` satisfies, so `works` must also require that no child has an `error`. The HTTP status stays 200.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `MultiQS.query` | consumer, unchanged | collapses only `SlugNotFound`, `query_not_found` and `tenant_not_available` into a denial |
| `QueryHandler.query` | consumer, unchanged | its `except TenantError` branch keeps `err.code` |

---

## 3. Module Breakdown

### Module 1: Outage reporting
- **Path**: `querysource/interfaces/connections.py`, `querysource/handlers/multi.py`, `docs/PER_TENANT_QUERIES.md`, `tests/tenants/test_tenant_bootstrap_lookup.py`, `tests/tenants/test_multi_handler_definition.py`

No new symbol. The signature of `get_query_slug` does not change (verified: `querysource/interfaces/connections.py:593`).

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Outage reporting | R6 | `Connection.get_query_slug` — verified: `querysource/interfaces/connections.py:593` | G1, G2 | one merged except branch, two conditions | ~15 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 15

### Worktree Strategy

One worktree, one task. FEAT-188's TASK-1025 depends on this feature being on `dev`; no file is shared with it.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_store_outage_is_retried_then_raised` | M1 | the attempts are used, then the same `TenantError` comes out |
| `test_store_outage_recovers_on_retry` | M1 | a 503 followed by a success returns the definition |
| `test_not_found_is_not_retried` | M1 | both 404 codes raise `SlugNotFound` after one read |
| `test_store_outage_reaches_multiqs_caller` | M1 | `MultiQS.query` raises the 503 through the real lookup |
| `test_multi_dry_run_store_outage_is_unknown` | M1 | `exists` is null, `works` is false |

### Validation Contract

tests:
- tests/tenants/test_tenant_bootstrap_lookup.py
- tests/tenants/test_multi_handler_definition.py
- tests/tenants/test_tenant_multi_dispatch.py
- tests/tenants/test_tenant_child_execution.py
- tests/multi/test_multiqs_principal.py
markers: none

## 5. Acceptance Criteria

- [ ] AC1. When the store answers 503 on every attempt, `get_query_slug` reads `max_retries` times and raises the original `TenantError` (`tenant_store_unavailable`, code 503).
- [ ] AC2. When a later attempt succeeds, the definition is returned.
- [ ] AC3. `query_not_found` and `tenant_not_available` still raise `SlugNotFound` with today's messages, after one attempt.
- [ ] AC4. `DriverError` keeps its retries and ends in `QueryException`.
- [ ] AC5. `MultiQS.query` for a stored slug raises the 503 `TenantError`, with and without a principal, never `SlugNotFound` or `QueryAccessDenied`.
- [ ] AC6. In the dry run a 503 child has `exists: null`, `error: "tenant_store_unavailable"` and the envelope has `works: false`; a missing child is unchanged; raw children do not affect `works`.
- [ ] AC7. `docs/PER_TENANT_QUERIES.md` states the meaning of `exists: null` with an `error`.
- [ ] AC8. Every test in the Validation Contract passes and `ruff check` reports nothing new on the changed files.

---

## 6. Codebase Contract

> Verified against `4c182770` (origin/dev, 2026-12-30).

```python
from querysource.tenant_errors import TenantError      # .error_code: str; .code: int, from OWNERSHIP_STATUS
from querysource.exceptions import SlugNotFound, QueryException
# querysource/interfaces/connections.py
async def get_query_slug(self, slug: str, evt=None, max_retries: int = 3, *, tenant: str | None = None) -> BaseModel   # line 593
# querysource/handlers/multi.py
async def test_slug(self, request: web.Request) -> web.StreamResponse
```

### Does NOT Exist (Anti-Hallucination)

- ~~`TenantError(code=503)`~~ — the status comes from `error_code`.
- ~~a `StoreUnavailable` exception~~ — compare `ex.code` with 503.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/interfaces/connections.py` | MODIFY | `except TenantError as ex:` | `querysource/interfaces/connections.py:633` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `except DriverError as ex:` | `querysource/interfaces/connections.py:641` | 1 |
| `querysource/handlers/multi.py` | MODIFY | `except TenantError as terr:` | `querysource/handlers/multi.py:582` | 1 |
| `querysource/handlers/multi.py` | MODIFY | `works = all(c['exists'] is not False and c['allowed'] is not False for c in children)` | `querysource/handlers/multi.py:605` | 1 |
| `docs/PER_TENANT_QUERIES.md` | MODIFY | `` `conditions` / `query` are omitted when `ignore_query` is set, mirroring the `` | `docs/PER_TENANT_QUERIES.md:241` | 1 |

---

## 7. Implementation Notes & Constraints

### Known Risks / Gotchas

- With the default three attempts, a request during an outage waits about 3 to 5 seconds before its 503, as it does today for a `DriverError`.
- Dry-run clients that read `exists` as a boolean see `null` for an outage. Raw children already use `null`.
- `TenantError` is a `QueryException` subclass: never let it reach a broader branch that wraps it.

### External Dependencies

None.

---

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Status: skipped (`/sdd-fix` authors the spec from ledger issues; there is no exploration document).

---

## 10. Documentation

- **Policy**: `none`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | sdd-fix | Initial version from the ledger issue |
