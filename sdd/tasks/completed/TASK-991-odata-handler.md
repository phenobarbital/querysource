# TASK-991: ODataService handler: discovery, metadata, entity sets

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-982, TASK-984, TASK-985, TASK-986, TASK-987, TASK-988
**Assigned-to**: unassigned

---

## Context

Spec §2 "Request flow" and §3 Module 9. The four route handlers, as a subclass of `QSUrlService` so the PBAC gate and capability probe are reused. Review findings R2 (authorise before any schema cache read), R5 (raw SQL excluded), R6 (stable pages) and the reauthorise-every-page rule land here.

---

## Scope

- Create `class ODataService(QSUrlService)` with `service_document`, `metadata`, `entity_set`, `count`; apply `credentials.opt_in` to the three read handlers.
- `entity_set` in this order: `bind_identity` → `resolver.resolve_definition` → `_enforce_slug_execute` → set `request["qs_definition"]` and `request["qs_odata_slug"]` → provider authorisation (`datasource:use`, `driver:use`) → `resolver.get` → `parse_query_options` → `effective_order` and `decode_skiptoken` → `page_window` → `resolve_capabilities` → `split` → `get_source(..., definition=, residual=plan)` → `query.query(output_format="iter")` → `build_collection`.
- `service_document` and `metadata` pass `authorize=` to `resolver.visible`: a handler method that resolves the provider for the definition as `QSUrlService.query` does (qsurl.py:101-112), enforces `datasource:use` and `driver:use`, closes the `QS`, and returns `SchemaAccess(allowed, cache_scope)` (PBAC `HTTPNotFound` → `allowed=False`). Provider resolution may precede the check; schema cache reads and `describe_columns` may not. `cache_scope` combines the authenticated user id, datasource and driver, and is `None` if any is unknown. `entity_set` runs the same method and passes its `cache_scope` to `resolver.get`.
- Map every failure to an OData error body: `ODataError`, `QSUrlError` (via `from_qsurl`), PBAC `HTTPNotFound` → `not_found`, unexpected provider failure → sanitized `execution` (log the cause, set `request["qs_execution_error"]`). `DataNotFound` or zero rows → empty collection. Always close the `QS`.
- `count` answers `501` with the OData body.
- Extend `querysource/odata/__init__.py` exports with `parse_query_options`, `EntitySchema`, `EdmProperty`, `SchemaResolver` (spec §2 New Public Interfaces).
- Tests in `tests/handlers/test_odata_service.py` with stub provider and resolver (pattern of `tests/handlers/test_qsurl_service.py`): every Integration Test of spec §4 that does not need real middleware — visibility, explicit opt-in, pushdown, paging, PBAC 404 body, count 501, direct visibility, resource denial, raw excluded, ordered pages, reauthorise continuation, user filtering, residual and errors.

**NOT in scope**: route and middleware registration, audit (TASK-992); real-middleware tests (TASK-992); companion transports (TASK-988).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/odata.py` | CREATE | ODataService |
| `querysource/odata/__init__.py` | MODIFY | Add public exports |
| `tests/handlers/test_odata_service.py` | CREATE | Handler tests with stubs |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
import logging
from aiohttp import web
from querysource import conf                                        # ODATA_* added by TASK-982
from querysource.auth import ResourceType                           # verified: querysource/handlers/qsurl.py (from ..auth import ResourceType)
from querysource.exceptions import DataNotFound, QueryException     # DataNotFound verified: querysource/providers/bigquery.py:11
from querysource.handlers.qsurl import QSUrlService                 # verified: querysource/handlers/qsurl.py:24
from querysource.qsurl import QSUrlError                            # verified: querysource/handlers/qsurl.py:13
from querysource.qsurl.translate import split                       # verified: querysource/handlers/qsurl.py:14
from querysource.odata.errors import ODataError                     # TASK-981
from querysource.odata.schema import SchemaResolver                 # TASK-984
from querysource.odata.parser import parse_query_options            # TASK-985
from querysource.odata.csdl import build_metadata, build_service_document   # TASK-986
from querysource.odata import payload                               # TASK-987
from querysource.odata.credentials import bind_identity, opt_in     # TASK-988
```

### Existing Signatures to Use
```python
# querysource/handlers/qsurl.py
class QSUrlService(AbstractHandler):                                                        # line 24
    async def query(self, request)                                                          # lines 27-159 — the flow to mirror:
        #   _enforce_slug_execute (49) -> resolve_capabilities (51) -> split(ir, caps, residual_scan=scan) (52)
        #   -> conditions = {**options, **params, **pushdown} (53)
        #   -> self.get_source(request, slug, conditions, driver=args, tenant=tenant,
        #                      definition=request.get('qs_definition'), residual=plan) (57-60)
        #   -> build_provider() -> _enforce_pbac datasource:use / driver:use (101-112)
    async def _enforce_slug_execute(self, request: web.Request, slug: str, tenant: str | None) -> None:               # line 170
    async def resolve_capabilities(self, request, slug: str, tenant: str | None) -> tuple[frozenset[str], bool]:     # line 264

# querysource/handlers/abstract.py
async def get_source(self, request, slug, conditions, **kwargs) -> QS:      # line 288
async def _get_user_session(self, request) -> Optional[SessionData]:        # line 313
async def _enforce_pbac(self, ...) -> None:                                 # line 335 (deny = web.HTTPNotFound) — read its parameters at 335-369

# querysource/queries/qs.py
async def build_provider(self):                                             # line 177
async def query(self, output_format: str | None = None):                    # line 457 -> (data, error)
async def close(self):                                                      # line 619
# querysource/qsurl/translate.py:136  split(ir, capabilities, *, residual_scan=True) -> (conditions, ResidualPlan)
#   conditions keys: fields, filter, ordering, _limit, _offset ; raises QSUrlError("unsupported"|"lower"|"cost")

# Feature modules (created by earlier tasks; signatures fixed by the spec)
# SchemaResolver(ttl=, logger=).visible(request, session, *, authorize) -> list[EntitySchema]
#   .resolve_definition(request, session, entity_set) -> LoadedDefinition
#   .get(request, definition, *, cache_scope=None) -> EntitySchema ; SchemaAccess(allowed, cache_scope)
# parse_query_options(schema, query) -> IR dict + "select" + "skiptoken"
# payload.effective_order / page_window / decode_skiptoken / encode_skiptoken / next_link / build_collection /
#   json_response / error_response ; payload.ODATA_HEADERS
# bind_identity(request) -> ODataIdentity ; opt_in(handler) -> handler
```

### Does NOT Exist
- ~~`DataOutput` for OData responses~~ — the handler builds its own responses
- ~~a decorator form of `opt_in` on methods of an instance~~ — apply it to the function objects in the class body (`entity_set = opt_in(entity_set)`) so `request.match_info.handler` carries the attribute; verify with a test that `ODataService().entity_set.__allow_apikeys__` is true
- ~~paging or a row cap inside `QS`~~ — the window is passed as IR `limit`/`offset` before `split`
- ~~tenant stores~~ — the default store only: pass `tenant=None`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/odata.py",
      "action": "CREATE"
    },
    {
      "path": "querysource/odata/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_odata_service.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/qsurl.py#QSUrlService",
    "sym:querysource/handlers/qsurl.py#QSUrlService._enforce_slug_execute",
    "sym:querysource/handlers/qsurl.py#QSUrlService.resolve_capabilities",
    "sym:querysource/qsurl/translate.py#split"
  ]
}
```

---

## Implementation Notes

- Authorise before touching the schema cache; a denied or unknown set is the same `404` OData body.
- Every continuation page repeats the whole chain; a changed definition revision invalidates the token (`parse`).
- Set the IR `sort` to the effective order and `limit`/`offset` to `fetch`/`offset` from `page_window` before calling `split`; when `emit` is 0 return an empty page without executing.
- Never serialise partial rows on failure; never put driver text in the response.
- `self.logger` only; debug diagnostics list option names and pushdown flags, never literal filter values.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Read `QSUrlService.query` lines 27-159 and `_enforce_pbac` 335-369 — *why*: the OData flow reuses their calls with exact parameters.
2. Write discovery and metadata — *why*: they share `bind_identity` and `resolver.visible`.
3. Write `entity_set` in the fixed order, with one `try/finally` closing the `QS`.
4. Write the central error mapper `_fail` and route every exception through it.
5. Extend the package exports.

### `querysource/handlers/odata.py` (CREATE)
```python
"""Read-only OData v4 front-end over the qsurl IR (FEAT-188)."""
from __future__ import annotations

from aiohttp import web

from .. import conf
from ..exceptions import DataNotFound
from ..odata import payload
from ..odata.credentials import bind_identity, opt_in
from ..odata.csdl import build_metadata, build_service_document
from ..odata.errors import ODataError
from ..odata.parser import parse_query_options
from ..odata.schema import SchemaResolver
from ..qsurl import QSUrlError
from ..qsurl.translate import split
from .qsurl import QSUrlService


class ODataService(QSUrlService):
    """OData service document, $metadata and entity-set reads."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.resolver = SchemaResolver(ttl=conf.ODATA_SCHEMA_CACHE_TTL, logger=self.logger)

    def _fail(self, request: web.Request, err: Exception) -> web.Response:
        """Map any failure to an OData error response; log unexpected causes, never return them."""
        # FILL IN: ODataError as is; QSUrlError -> ODataError.from_qsurl; web.HTTPNotFound -> not_found;
        # web.HTTPUnauthorized/HTTPForbidden re-raised (the challenge middleware formats them);
        # anything else -> "execution" + request["qs_execution_error"] = True — bounded by AC3, AC6.
        raise NotImplementedError

    async def service_document(self, request: web.Request) -> web.Response:
        """Entity sets the caller may execute."""
        # FILL IN: bind_identity -> session -> self.resolver.visible(authorize=...) -> build_service_document.
        raise NotImplementedError

    async def metadata(self, request: web.Request) -> web.Response:
        """CSDL for the same entity sets, application/xml with the OData-Version header."""
        raise NotImplementedError  # FILL IN: same visibility path as service_document — bounded by AC1

    async def entity_set(self, request: web.Request) -> web.Response:
        """One page of an entity set (step order fixed in the task Scope)."""
        query = None
        try:
            # FILL IN: the ordered chain of Scope item 2 — bounded by AC2, AC4, AC6, AC8, R2, R6.
            raise NotImplementedError
        except Exception as err:  # noqa: BLE001 - every failure leaves as an OData body
            return self._fail(request, err)
        finally:
            if query is not None:
                await query.close()

    async def count(self, request: web.Request) -> web.Response:
        """501 with an OData error body."""
        return payload.error_response(ODataError("unsupported", "$count is not supported", target="$count"))

    service_document = opt_in(service_document)
    metadata = opt_in(metadata)
    entity_set = opt_in(entity_set)
```
**Why**: Subclassing keeps `qsurl.py` untouched. Applying `opt_in` to the functions in the class body puts the marker on the function the router resolves. `except Exception` is deliberate here: the handler's contract is that no failure leaves without the OData envelope; `CancelledError` is a `BaseException` and passes through.

### `querysource/odata/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-981: grep -c '^from .errors import ERROR_STATUS, ODataError' querysource/odata/__init__.py)
# AFTER — insert below `from .errors import ERROR_STATUS, ODataError`
from .parser import parse_query_options
from .schema import EdmProperty, EntitySchema, SchemaResolver

# REPLACE the `__all__` tuple WITH
__all__ = ("ERROR_STATUS", "EdmProperty", "EntitySchema", "ODataError", "SchemaResolver", "parse_query_options")
```
**Why**: Spec §2 "New Public Interfaces". Done here because parser and schema exist only now.

### FILL IN checklist
- [ ] `_fail` — the mapping table
- [ ] `service_document` / `metadata`
- [ ] `entity_set` — the ordered chain, paging and next link
- [ ] `tests/handlers/test_odata_service.py` — the listed integration tests with stubs

---

## Review note (from TASK-988)

`bind_identity` is synchronous and, for a cookie or Navigator bearer, only reads `request["user_session"]`;
it raises `401` if nothing loaded it. Before calling it, when the mechanism is neither `apikey` nor `entra`
and there is no `X-API-KEY` header, `await self._get_user_session(request)`. Never load a session for a key
or Entra caller. For a Navigator bearer, refuse (`401`) if the loaded session's user differs from the token
owner in `request["userdata"]` (a foreign cookie must not win). Test a cookie caller, a bearer caller and a
bearer with another user's cookie.

---

## Verified interfaces (re-checked after TASK-985..988 merged)

- `parse_query_options(schema, query)["sort"]` is `[{"column": str, "order": "asc"|"desc"}]` (physical columns).
- `payload.effective_order(schema, sort)` takes and returns `(column, descending: bool)` tuples. Convert the
  parser's dicts to tuples before it, and convert the result back to `{"column", "order"}` dicts before `split`.
  Pass the same tuple list to `decode_skiptoken` / `encode_skiptoken`.
- `payload.page_window(top, skip, returned, page_size) -> (offset, emit, fetch)`.
- When `split` leaves the sort residual (`plan.sort`), every effective sort column must be in the fetched rows:
  if `fields` is non-empty (a `$select`), add the missing sort columns to `fields`; `build_collection` projects
  the response by `select`. Test `$select` without the key on a provider with no sort capability.
- Read the real signatures of `payload.build_collection`, `csdl.build_metadata`, `build_service_document` and
  `SchemaResolver` in the source before calling them; the source wins over this file.

---

## Acceptance Criteria

- [ ] Discovery and `$metadata` list exactly the enabled, eligible, authorised sets (AC1).
- [ ] `$select`, `$filter`, `$orderby`, `$top`, `$skip` reach the `QS` conditions as the equivalent qsurl request would (AC2).
- [ ] Responses carry `OData-Version: 4.0`; an empty result is `200` with `"value": []` (AC3).
- [ ] Three pages linked by `@odata.nextLink` return every row once, including ties; `$top` caps the total; the last page has no link (AC4).
- [ ] A PBAC deny on slug, datasource or driver is a `404` OData body, before any prepare or capability probe.
- [ ] Access revoked between pages → `404` on the next page; a changed revision → `400`.
- [ ] Residual evaluation below the cap matches pushdown; above `QSURL_MAX_RESIDUAL_ROWS` → `400` code `cost` (AC6).
- [ ] A provider failure → `500` code `execution` with no driver text; the `QS` is closed on every path.
- [ ] Both `$count` forms → `501`.
- [ ] `ODataService().entity_set.__allow_apikeys__` is true.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/handlers/test_odata_service.py -q`

---

## Test Specification

```python
# tests/handlers/test_odata_service.py
# Pattern: tests/handlers/test_qsurl_service.py (stub QS / provider, mocked request). Read it first and
# reuse its fixtures' shape; do not import its private helpers.
import pytest
from querysource.handlers.odata import ODataService

def test_handlers_are_marked_for_apikeys():
    service = ODataService()
    for name in ("service_document", "metadata", "entity_set"):
        assert getattr(getattr(service, name), "__allow_apikeys__", False) is True

async def test_odata_count_is_501():
    ...  # FILL IN: both /odata/Sales/$count and $count=true paths give 501 with the OData envelope

# also (one test each, names from spec §4): test_odata_service_document_visibility, test_odata_explicit_opt_in,
# test_odata_entity_set_pushdown, test_odata_paging_nextlink, test_odata_pbac_deny_is_404_odata_body,
# test_odata_direct_visibility, test_odata_resource_denial, test_odata_raw_excluded, test_odata_ordered_pages,
# test_odata_reauthorize_continuation, test_odata_user_filtering, test_odata_residual_and_errors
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
   `parrot sdd task close TASK-991 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-991
- Feature: querysource-powerbi
- Implementation SHA: bb29102151bbc08476b3b8b05bccd622115a1302
- Closed at (UTC): 2026-12-29T17:47:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | 380 passed, only the 2 failures and 8 errors of issue:3b86ce370b7e |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 · Duration: 338s · Tokens: n/a |
