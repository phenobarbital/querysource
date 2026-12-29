# TASK-987: OData payload, paging window and skiptoken

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-981, TASK-983, TASK-984
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6. Builds the OData JSON collection, the context URL, the continuation token and the HTTP responses, and holds the pure paging arithmetic the handler uses (review finding R6: complete, duplicate-free pages).

---

## Scope

- Implement `context_url`, `encode_skiptoken`, `decode_skiptoken`, `build_collection`, `json_response`, `error_response` with the spec signatures.
- Add the pure helpers `effective_order(schema, sort)` (append missing key or `stable_order` columns ascending), `page_window(top, skip, returned, page_size)` and `next_link(base_url, schema, query, token)`.
- Tests: `test_context_url_select`, `test_skiptoken_roundtrip_and_mismatch`, `test_empty_collection_is_200`, `test_odata_token_scope`, the payload half of `test_odata_virtual_projection`.

**NOT in scope**: running queries, authorisation, option parsing (TASK-985).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/payload.py` | CREATE | Payload and paging helpers |
| `tests/odata/test_payload.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
import base64, hashlib, json
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo
from aiohttp import web                                   # verified: querysource/queries/query_log.py:13
from querysource.odata.errors import ODataError           # created by TASK-981
from querysource.odata.edm import normalize_value         # created by TASK-983
from querysource.odata.schema import ROWID, EntitySchema  # created by TASK-984
```

### Existing Signatures to Use
```python
# querysource/odata/schema.py (created by TASK-984; fields fixed by spec §2 Data Models)
class EdmProperty(BaseModel, frozen=True):
    name: str; column: str; edm_type: str; nullable: bool = True
    precision: int | None = None; scale: int | None = None; virtual: bool = False
class EntitySchema(BaseModel, frozen=True):
    entity_set: str; slug: str; properties: tuple[EdmProperty, ...]; key: tuple[str, ...]
    stable_order: tuple[str, ...]; partition_column: str | None; timezone: str = "UTC"
    revision: str; source: Literal["declared", "prepare"]
# querysource/odata/errors.py (TASK-981): ODataError(kind, message, *, target=None); .status ; .to_dict()
# querysource/odata/edm.py (TASK-983): normalize_value(value, edm, *, tz=timezone.utc) -> Any  (Decimal stays Decimal, plain notation)
```

### Does NOT Exist
- ~~`DataOutput` / `jsonWriter` for OData~~ — not used: they answer empty results with 204 and a non-OData envelope
- ~~result paging in `QS`~~ — the window is computed here and pushed as limit/offset by the handler
- ~~a keyset cursor~~ — the token carries an offset and a fingerprint only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/payload.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/test_payload.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- The fingerprint is SHA-256 over a canonical JSON tuple of entity set, `schema.revision`, effective order and the supported system options except `$skiptoken`; it detects mismatch, it is not a signature.
- `json_response` must serialise `Decimal` as a JSON number in plain notation: use `json.dumps` with a `default` that is never reached for Decimal by pre-rendering, or a custom encoder; assert no exponent in the test.
- The next link uses the configured base URL and the resolved entity-set name; it preserves `$select`, `$filter`, `$orderby`, `$top`, `$skip` and drops everything else.
- `build_collection` emits only the requested properties, fills `__rowid` as `first_rowid + index` and `<partition>_date` from the real column in the schema zone.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Write the pure helpers and their tests first — *why*: paging errors are silent data loss in Power BI.
2. Write the token codec — *why*: every malformed case must be `parse`.
3. Write the collection and the responses.

### `querysource/odata/payload.py` (CREATE)
```python
"""OData JSON payloads, the paging window and the continuation token."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from aiohttp import web

from .errors import ODataError
from .schema import EntitySchema

ODATA_JSON: str = "application/json;odata.metadata=minimal;charset=utf-8"
ODATA_HEADERS: dict[str, str] = {"OData-Version": "4.0"}
LINK_OPTIONS: tuple[str, ...] = ("$select", "$filter", "$orderby", "$top", "$skip")


def context_url(base_url: str, schema: EntitySchema, select: Sequence[str] | None) -> str:
    """<base>/$metadata#<EntitySet>, or ...#<EntitySet>(a,b) with a selection."""
    suffix = f"({','.join(select)})" if select else ""
    return f"{base_url}/$metadata#{schema.entity_set}{suffix}"


def effective_order(schema: EntitySchema, sort: Sequence[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Client sort (column, descending) completed with the missing key or stable_order columns ascending."""
    # FILL IN: keep explicit directions; no duplicates — bounded by R6 / test_odata_ordered_pages.
    raise NotImplementedError


def page_window(top: int | None, skip: int, returned: int, page_size: int) -> tuple[int, int, int]:
    """Return (offset, emit, fetch): offset = skip + returned; emit = min(page_size, top - returned);
    fetch = emit + 1 (lookahead). emit is 0 when top is exhausted or zero."""
    # FILL IN: exactly the arithmetic of spec §3 Module 6 third rule.
    raise NotImplementedError


def encode_skiptoken(returned: int, schema: EntitySchema, query: Mapping[str, str],
                     order: Sequence[tuple[str, bool]]) -> str:
    """Base64url JSON {"o": returned, "f": fingerprint}."""
    raise NotImplementedError  # FILL IN: canonical fingerprint as described in the notes


def decode_skiptoken(token: str, schema: EntitySchema, query: Mapping[str, str],
                     order: Sequence[tuple[str, bool]]) -> int:
    """Rows already returned. Raises ODataError("parse") on a malformed, mismatched or non-positive token."""
    raise NotImplementedError  # FILL IN: every decoding failure maps to "parse", target "$skiptoken"


def next_link(base_url: str, schema: EntitySchema, query: Mapping[str, str], token: str) -> str:
    """Continuation URL built from the configured root, LINK_OPTIONS of the request and the token."""
    raise NotImplementedError  # FILL IN: percent-encode values; never copy unknown options or credentials


def build_collection(rows: Sequence[Mapping[str, Any]], schema: EntitySchema, *, base_url: str,
                     select: Sequence[str] | None, first_rowid: int, next_link: str | None) -> dict:
    """Envelope with normalised values, __rowid and <partition>_date filled in, requested properties only."""
    raise NotImplementedError  # FILL IN: bounded by AC3, AC11 and test_odata_virtual_projection


def json_response(body: dict, *, status: int = 200) -> web.Response:
    """OData JSON response with the version header."""
    raise NotImplementedError  # FILL IN: Decimal as plain JSON number; content type ODATA_JSON


def error_response(err: ODataError, *, headers: Mapping[str, str] | None = None) -> web.Response:
    """Error envelope with err.status, the version header and any extra headers (e.g. the challenge)."""
    return json_response(err.to_dict(), status=err.status) if headers is None else _with_headers(err, headers)
```
**Why**: Signatures are the spec skeleton plus three pure helpers. `error_response` takes optional headers so TASK-988 can attach `WWW-Authenticate`; implement `_with_headers` as a private helper or inline it.

### FILL IN checklist
- [ ] `effective_order`, `page_window`
- [ ] `encode_skiptoken` / `decode_skiptoken` / `next_link`
- [ ] `build_collection`, `json_response`, `error_response` (replace the `_with_headers` reference with real code)
- [ ] `tests/odata/test_payload.py`

---

## Acceptance Criteria

- [ ] `context_url` gives the `#Set(a,b)` form with a selection.
- [ ] Token round-trip returns the offset; a changed filter, order, entity set or revision, a negative or zero offset and garbage all raise `parse`.
- [ ] `page_window`: `$top=0` → emit 0; `$top` smaller than a page caps emit; the lookahead is one row.
- [ ] An empty row list gives `{"@odata.context": ..., "value": []}` and status 200.
- [ ] A selected virtual date is present while its physical column is absent unless selected; `__rowid` counts from `first_rowid`.
- [ ] The next link starts with the configured base URL and contains no option outside `LINK_OPTIONS` plus `$skiptoken`.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_payload.py -q`

---

## Test Specification

```python
# tests/odata/test_payload.py
import pytest
from querysource.odata.errors import ODataError
from querysource.odata import payload
from querysource.odata.schema import EdmProperty, EntitySchema

@pytest.fixture
def schema():
    props = (EdmProperty(name="sale_id", column="sale_id", edm_type="Edm.Int64", nullable=False),
             EdmProperty(name="note", column="note", edm_type="Edm.String"))
    return EntitySchema(entity_set="Sales", slug="sales", properties=props, key=("sale_id",), revision="r1", source="declared")

def test_context_url_select(schema):
    assert payload.context_url("https://h.test/odata", schema, ["sale_id", "note"]).endswith("#Sales(sale_id,note)")

def test_skiptoken_roundtrip_and_mismatch(schema):
    order = [("sale_id", False)]
    token = payload.encode_skiptoken(10, schema, {"$filter": "sale_id gt 1"}, order)
    assert payload.decode_skiptoken(token, schema, {"$filter": "sale_id gt 1"}, order) == 10
    with pytest.raises(ODataError):
        payload.decode_skiptoken(token, schema, {"$filter": "sale_id gt 2"}, order)

def test_page_window():
    assert payload.page_window(None, 0, 0, 5) == (0, 5, 6)
    assert payload.page_window(7, 3, 5, 5) == (8, 2, 3)
    assert payload.page_window(0, 0, 0, 5)[1] == 0

# also: test_empty_collection_is_200, test_odata_token_scope, test_effective_order, test_virtual_projection, test_next_link_is_clean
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
   `parrot sdd task close TASK-987 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-987
- Feature: querysource-powerbi
- Implementation SHA: aff3e1c055b0515429435f0b28fc5e05a72d25f9
- Closed at (UTC): 2026-12-29T14:32:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | 241 passed, only the 2 failures and 8 errors of issue:3b86ce370b7e |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 84s · Tokens: n/a |
