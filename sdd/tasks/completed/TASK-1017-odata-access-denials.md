# TASK-1017: Map access denials to OData 404 and 403

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-1016
**Assigned-to**: unassigned
**Discovered-from**: `issue:c703affa4d6e`

---

## Context

`ODataService._fail` knows only `ODataError`, `QSUrlError` and HTTP exceptions. A `QueryAccessDenied` or
`UserFilterDenied` raised while the query is built or run answers `500 execution` and sets `qs_execution_error`. It
fails closed, but misleads the client and the audit. `SchemaResolver._describe` hides the same two exceptions one step
earlier: both are `QueryException`, so they become `500 schema`. A definition store that is down
(`TenantError` with code 503) also answers 500.

## Scope

- `_fail`: `QueryAccessDenied` -> `not_found`, with the text an unknown set gets; `UserFilterDenied` -> `forbidden`,
  generic text; `TenantError` with code 503 -> `unavailable`. None of them sets `qs_execution_error`.
- `_describe` lets the two denials through; `visible` omits the set they refer to, so discovery still answers 200.

**NOT in scope**: provider connection failures, other handlers, the challenge middleware (TASK-1016).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/odata.py` | MODIFY | `_fail` |
| `querysource/odata/schema.py` | MODIFY | `_describe`, `visible` |
| `docs/ODATA.md` | MODIFY | 403 row names per-user filter refusals |
| `tests/handlers/test_odata_service.py` | MODIFY | denial tests |
| `tests/odata/test_schema.py` | MODIFY | probe denial tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from ..exceptions import QueryAccessDenied, UserFilterDenied   # querysource/exceptions.py:63, :74
from ..tenant_errors import TenantError                        # .code is the HTTP status, .error_code the name
```
`schema.py` already imports `TenantError` and `QueryException`.

### Existing Signatures to Use
```python
class QueryAccessDenied(QueryException): def __init__(self, message: str = None)          # code 404
class UserFilterDenied(QueryException): def __init__(self, ..., reason_code=..., slug=...) # code 403; read it before use
class ODataService: def _fail(self, request, err) -> web.Response
class SchemaResolver: async def visible(...); async def _describe(self, request, definition) -> list[dict]
```
`QS.build_provider` re-raises both denials unwrapped (`querysource/queries/qs.py`, the `except (RawQueryPlaceholderError, ...)` clause).

### Does NOT Exist
- ~~`unavailable` in `ERROR_STATUS` on `dev`~~ — TASK-1016 adds it.
- ~~`reason_code` in a response~~ — it is for logs only; never return it.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/handlers/odata.py", "action": "MODIFY"},
    {"path": "querysource/odata/schema.py", "action": "MODIFY"},
    {"path": "docs/ODATA.md", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_service.py", "action": "MODIFY"},
    {"path": "tests/odata/test_schema.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/handlers/odata.py#ODataService._fail",
    "sym:querysource/odata/schema.py#SchemaResolver.visible",
    "sym:querysource/odata/schema.py#SchemaResolver._describe"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Extend `_fail` — *why*: every handler method leaves through it.
2. Let denials out of `_describe` and catch them in `visible` in the same commit — *why*: otherwise one refused slug breaks discovery for the caller.

### `querysource/handlers/odata.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if isinstance(err, web.HTTPNotFound):')
# REPLACE that `if` line, keeping its body
        if isinstance(err, (web.HTTPNotFound, QueryAccessDenied)):
# AFTER its body
        if isinstance(err, UserFilterDenied):
            return payload.error_response(ODataError("forbidden", "Forbidden"))
        if isinstance(err, TenantError) and err.code == 503:
            self.logger.error("OData definition store unavailable: %s", err.error_code)
            return payload.error_response(ODataError("unavailable", "Service Unavailable"))
```

### `querysource/odata/schema.py` (MODIFY)
```python
# In _describe: occurrences of `except ODataError:` = 1 (verified) — REPLACE with
        except (ODataError, QueryAccessDenied, UserFilterDenied):
# In visible: AFTER the existing `except ODataError as err:` clause of the loop
            except (QueryAccessDenied, UserFilterDenied):
                self.logger.info("Omitting OData schema for slug %r: access denied", definition.identity.slug)
```
**Why**: `QueryAccessDenied` must be indistinguishable from an unknown set (AC1).

### FILL IN checklist
- [ ] handler tests: each denial raised from the probe, from the execution `build_provider` and from `query()`; assert status, body, absent `qs_execution_error`, closed resources, and that the message or `reason_code` never leaks
- [ ] `TenantError(..., error_code="tenant_store_unavailable")` -> 503
- [ ] resolver tests: `_describe` propagates, `visible` omits only that set

## Acceptance Criteria

- [ ] `QueryAccessDenied` answers the same body as an unknown entity set; `UserFilterDenied` answers `403 forbidden`.
- [ ] Neither marks `qs_execution_error`; unexpected failures still do and still answer a sanitised 500.
- [ ] Discovery answers 200 without the refused set.
- [ ] `ruff check` passes on every touched Python file.

## Validation Commands

- `pytest tests/handlers/test_odata_service.py -q`
- `pytest tests/odata/test_schema.py -q`
- `pytest tests/handlers/test_odata_wiring.py -q`
- `pytest tests/odata/test_docs.py -q`

## Completion Note


- Task: TASK-1017
- Feature: querysource-powerbi
- Implementation SHA: a14562cefee94de3b9ba9eb040c42096495de86d
- Closed at (UTC): 2026-12-29T20:39:07+00:00
- Fix commits: a14562cefee94de3b9ba9eb040c42096495de86d

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| checks | merge tier 2295 passed, 3 skipped; engine lint not performed (black missing) |
| feedback | coder-feedback:0a4b4cfe426a04f395194376 — 403 docs row lost 'other refusals'; fixed in a14562ce |
| retry | attempt 1 on gpt-5.6-terra failed: model not supported with a ChatGPT account |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 · Duration: 351s · Tokens: n/a |
