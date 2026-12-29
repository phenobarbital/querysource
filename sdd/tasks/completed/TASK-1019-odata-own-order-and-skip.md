# TASK-1019: Honour $orderby over a slug's own ORDER BY and bound $skip

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-1018
**Assigned-to**: unassigned
**Discovered-from**: `issue:3b8c99eaa7c7`

---

## Context

Point 3 of `issue:3b8c99eaa7c7`. `SQLParser.order_by` extends an outer `ORDER BY` already present in the slug: the
requested keys become tie-breakers, so `$orderby` has no visible effect (AC2). A definition whose stored conditions
carry `order_by` behaves the same, because the parser puts `order_by` before `ordering`. Separately, a `$skip` near or
above 2**63 overflows the database's OFFSET and answers 500 instead of 400.

## Scope

- When the definition brings its own outer order, keep SORT, LIMIT and OFFSET out of the pushdown, so the residual
  stage orders and windows in memory.
- Refuse a window that starts beyond 2**63 - 1 with `400 parse`, target `$skip`.
- Document that such slugs are ordered in memory, under `QSURL_MAX_RESIDUAL_ROWS`.

**NOT in scope**: `SQLParser.order_by` (other callers rely on it), rewriting the slug's SQL, qsurl's own handler, a
slug's own `LIMIT`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/odata.py` | MODIFY | `_has_own_order`, `_pushdown_limits` |
| `querysource/odata/payload.py` | MODIFY | `page_window` bound |
| `docs/ODATA.md` | MODIFY | "What runs in the database" |
| `tests/handlers/test_odata_service.py` | MODIFY | ordering and window tests |
| `tests/odata/test_payload.py` | MODIFY | window bound |

## Codebase Contract (Anti-Hallucination)

### Existing Signatures to Use
```python
# querysource/handlers/odata.py
@staticmethod
def _pushdown_limits(definition, capabilities) -> tuple[frozenset[str], frozenset[str]]
caps.SORT, caps.LIMIT, caps.OFFSET                 # querysource/qsurl/capabilities.py, imported as caps
# querysource/odata/payload.py
def page_window(top: int | None, skip: int, returned: int, page_size: int) -> tuple[int, int, int]
ODataError                                         # already imported in both modules
# definition.runtime: QueryModel with .query_raw, .conditions
```
`split` already windows in memory when SORT is missing: see `NO_SORT` in `tests/handlers/test_odata_service.py`.

### Does NOT Exist
- ~~a Python-callable top-level keyword finder~~ — `_find_kw_at_depth` is a `cdef` function in `sql.pyx`.
- ~~`runtime.ordering` as a prefix~~ — the parser uses it only when the request has no order; every OData request has one.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/handlers/odata.py", "action": "MODIFY"},
    {"path": "querysource/odata/payload.py", "action": "MODIFY"},
    {"path": "docs/ODATA.md", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_service.py", "action": "MODIFY"},
    {"path": "tests/odata/test_payload.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/handlers/odata.py#ODataService._pushdown_limits",
    "sym:querysource/odata/payload.py#page_window"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Bound the window — *why*: `page_window` sees `$skip` plus the rows already returned, so one check covers both.
2. Detect the slug's own order, ignoring literals, comments and anything in parentheses — *why*: an `ORDER BY` in a
   subquery or `OVER (...)` does not order the result, and a false positive would cost the row cap.

### `querysource/odata/payload.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'emit = page_size if top is None')
# BEFORE — insert above that line
    if skip + returned > MAX_OFFSET:
        raise ODataError("parse", "The requested window is out of range.", target="$skip")
```
with `MAX_OFFSET: int = 2**63 - 1` beside `LINK_OPTIONS`; `decode_skiptoken` uses the same bound.

### `querysource/handlers/odata.py` (MODIFY)
```python
_SQL_TOKENS = re.compile(
    r"'(?:[^']|'')*'|\"[^\"]*\"|`[^`]*`|--[^\n]*|/\*.*?\*/|(?P<open>\()|(?P<close>\))|(?P<order>\border\s+by\b)",
    re.IGNORECASE | re.DOTALL,
)
_ORDER_CAPABILITIES: frozenset[str] = frozenset({caps.SORT, caps.LIMIT, caps.OFFSET})


def _has_own_order(runtime: Any) -> bool:
    """Return whether the definition orders its own result, which the parser would put first."""
    if (getattr(runtime, "conditions", None) or {}).get("order_by"):
        return True
    depth = 0
    for token in _SQL_TOKENS.finditer(str(getattr(runtime, "query_raw", "") or "")):
        if token["open"]:
            depth += 1
        elif token["close"]:
            depth -= 1
        elif token["order"] and depth == 0:
            return True
    return False
```
In `_pushdown_limits`, after the filter rule: `if _has_own_order(runtime): capabilities = capabilities - _ORDER_CAPABILITIES`.
FILL IN: a stored `ordering` condition — the request's own `ordering` replaces it; confirm that with a test, and the
`order_by` one against the real parser, not a stub.

**Why**: the in-memory path already exists, is stable and is bounded by `QSURL_MAX_RESIDUAL_ROWS` (AC6).

### FILL IN checklist
- [ ] pages of a slug with an outer `ORDER BY` follow `$orderby`, and `_limit`/`_offset`/`ordering` are absent from the pushed conditions
- [ ] subquery, `OVER (ORDER BY ...)`, quoted and commented `order by` keep the pushdown
- [ ] `$skip=9223372036854775807` is accepted, `9223372036854775808` and a 30-digit value answer 400 without running a query

## Acceptance Criteria

- [ ] `$orderby` decides the order for a slug with its own `ORDER BY`, across pages, each row once (AC2, AC4).
- [ ] Slugs without an outer order push down exactly what they did.
- [ ] No `$skip` value answers 500.
- [ ] `ruff check` passes on every touched Python file.

## Validation Commands

- `pytest tests/handlers/test_odata_service.py -q`
- `pytest tests/odata/test_payload.py -q`
- `pytest tests/odata/test_sql_rendering.py -q`
- `pytest tests/odata/test_docs.py -q`

## Completion Note


- Task: TASK-1019
- Feature: querysource-powerbi
- Implementation SHA: 43ecaa2520df06b5f26a03d84043b947a51cf772
- Closed at (UTC): 2026-12-29T20:49:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| checks | merge tier 2311 passed, 3 skipped; engine lint not performed (black missing) |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 346s · Tokens: n/a |

Post-feature code review (4aa06014): the own-order detector disagreed with SQLParser.order_by for commented or quoted "order by"; those slugs now order in memory. The task blueprint had asked for the old behaviour. Deferred: issue:c0d7e9275092.
