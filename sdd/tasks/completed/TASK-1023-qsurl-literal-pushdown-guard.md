# TASK-1023: Keep syntax-like qsurl literals out of the parsers

**Feature**: FEAT-191 — SQL parser filter-value hardening
**Spec**: `sdd/specs/parsers-abstract-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:72e7a820c7b7`
**Discovered-from**: `issue:e18d6e065ed3`

---

## Context

Implements spec Module 4 (G6). A qsurl string literal is data, but the parsers read some text as syntax: `'!x'` negates,
`'null'` becomes `IS NULL`, `'NOT BETWEEN 1 AND 2'` becomes a range, and a list headed by `'<'` becomes a comparison.
It also records why an unfiltered query is allowed on Cassandra.

---

## Scope

**Ladder**: R7 · reuses `is_udf_keyword`, `PG_CONSTANTS` and `_DATE_RE` · est. 40 LOC

- Add `_is_reinterpreted` and `_literal_pushable`, and use them in `_split_filter` when `strict_literals` is False.
- Document in `docs/QSURL.md` which literals are evaluated in memory, and why unfiltered queries pass the cost guard.
- Pin the unfiltered behaviour with a test.

**NOT in scope**: `strict_literals=True` (OData), the handlers, the qsurl grammar, making the cost guard refuse unfiltered queries.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/qsurl/translate.py` | MODIFY | literal guard; comment on rule 8 |
| `docs/QSURL.md` | MODIFY | literals and cost guard |
| `tests/qsurl/test_reinterpreted_literals.py` | CREATE | tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `ce17aab9`.

### Verified Imports
```python
from querysource.qsurl import QSUrlError
from querysource.qsurl import capabilities as caps
from querysource.qsurl.translate import split
```
`translate.py` already imports `is_udf_keyword`, `PG_CONSTANTS` and `caps`.

### Existing Signatures to Use
```python
def _strict_pushable(leaf: dict) -> bool                     # translate.py:54, OData only, do not change
def _split_filter(node, capabilities, *, strict_literals=False, residual_columns=frozenset())
_TEXT_OPS: frozenset[str]        # partial-matching operators; their operand is quoted raw by the builders
_DATE_RE: re.Pattern[str]        # matches a leading YYYY-MM-DD
```
`tests/qsurl/test_translate.py` has the `_ir` and `_leaf` helpers and the `BASE`, `SQL` and `PG` capability sets.

### Does NOT Exist
- ~~`translate.is_operator`~~ — no operator helper exists in this module

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/qsurl/translate.py",
      "action": "MODIFY"
    },
    {
      "path": "docs/QSURL.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/qsurl/test_reinterpreted_literals.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/qsurl/translate.py#_split_filter",
    "sym:querysource/qsurl/translate.py#_strict_pushable",
    "sym:querysource/qsurl/translate.py#split"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Pure Python: no rebuild is needed.
- Do not reuse `_strict_pushable`: it refuses `!=`, number-like strings and apostrophes, which would turn ordinary qsurl
  filters into full scans, or into errors on Cassandra.
- A literal kept in memory on a `residual_scan=False` provider may raise the existing `cost` error. That is correct.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two functions below `_strict_pushable`.
2. Use them in `_split_filter`.
3. Add the tests and the documentation.

### `querysource/qsurl/translate.py` (MODIFY)
```python
# AFTER — insert below the `_strict_pushable` function (verified: querysource/qsurl/translate.py:54)
# First characters that a parser reads as an operator, a function, a container or a quote.
_SIGILS: frozenset[str] = frozenset("!@|&<>$~^?*#([{'\"")
# Whole values that a parser replaces or emits unquoted, compared upper-cased.
_SENTINELS: frozenset[str] = frozenset({"NULL", "NONE", "TRUE", "FALSE"})
# First items that turn a list into a comparison.
_LIST_OPERATORS: frozenset[str] = frozenset({"<", ">", ">=", "<=", "<>", "!=", "IS", "IS NOT"})


def _is_reinterpreted(value: object) -> bool:
    """True when a parser would read the text ``value`` as syntax instead of data."""
    if not isinstance(value, str) or not value:
        return False
    word = " ".join(value.upper().split())
    return (
        value[0] in _SIGILS
        or word in _SENTINELS
        or word in PG_CONSTANTS
        or word.startswith(("BETWEEN ", "NOT BETWEEN "))
        or is_udf_keyword(value)
    )


def _literal_pushable(leaf: dict) -> bool:
    """True when the literals of ``leaf`` keep their meaning through the parsers."""
    expr = leaf["expression"]
    value = leaf.get("value")
    if expr in ("is_null", "not_null") or expr in _TEXT_OPS:
        return True
    if isinstance(value, list):
        # FILL IN: False when any item is reinterpreted, when the first item (upper-cased) is in _LIST_OPERATORS, or
        #          when any item is date-like text (a two-date list is read as BETWEEN) — bounded by AC10
        return False
    return not _is_reinterpreted(value)

# In _split_filter, change the `safe = ...` expression above
# `result = _leaf_pushdown(child, capabilities) if safe else None` (:162, 1 occurrence)
            literal_ok = _strict_pushable(child) if strict_literals else _literal_pushable(child)
            safe = child.get("column") not in residual_columns and literal_ok

# ABOVE `if not residual_scan and plan.filter is not None and not conditions.get("filter"):` (:380, 1 occurrence)
    # An unfiltered query passes on purpose: nothing would be discarded in memory, and the slug's own
    # WHERE, which is not visible here, may already bound the read.
```
**Why this shape**: values that only need quoting are still pushed, because the builders quote them.

### `docs/QSURL.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: docs/QSURL.md:219). Insert above `## Cost guard` -->
FILL IN: a short paragraph listing the string literals that are evaluated in memory, with one example.
<!-- At the end of the `## Cost guard` section -->
FILL IN: two sentences on why an unfiltered query is not rejected, and advice to add `:top(n)`.
```

### `tests/qsurl/test_reinterpreted_literals.py` (CREATE)
```python
"""FEAT-191: qsurl literals are data, even when they look like parser syntax."""
from __future__ import annotations

import pytest

from querysource.qsurl.translate import split

# FILL IN: _ir and _leaf helpers as in tests/qsurl/test_translate.py, then the Test Specification rows
```

### FILL IN checklist
- [ ] `_literal_pushable` — list rule; bounded by AC10
- [ ] `docs/QSURL.md` — two texts; bounded by AC10 and AC11
- [ ] tests — the rows below

---

## Acceptance Criteria

- [ ] AC10 and AC11 of the spec
- [ ] The OData rendering tests pass unchanged
- [ ] `ruff check` passes on the Python files of this task

---

## Validation Commands

- `pytest tests/qsurl/test_reinterpreted_literals.py -q`
- `pytest tests/qsurl/test_translate.py -q`
- `pytest tests/qsurl/test_docs.py -q`
- `pytest tests/qsurl/test_qs_residual.py -q`
- `pytest tests/odata/test_sql_rendering.py -q`

---

## Test Specification

- In memory, for `==`, `!=` and `<`: `!x`, `null`, `None`, `true`, `@today`, `BETWEEN 1 AND 2`, `not  between 1 and 2`,
  `TODAY`, `CURRENT_DATE`, `[1]`, `{x}`, `'x'`.
- In memory, as lists: `["<", "x"]`, `["is not", "x"]`, `["2026-01-01", "2026-01-02"]`, `["a", "null"]`.
- Pushed: `O'Brien`, `12345`, `!= x`, `["a", "b"]`, `5`, `True` (boolean), `is_null`, `contains "!x!"`.
- `split` with no filter, with and without a limit, and `residual_scan=False`: no error.

---

## Agent Instructions

1. Work in the feature worktree and read the spec first.
2. Re-check every anchor with `grep -c` before editing.
3. Implement the blueprint and complete every `FILL IN`.
4. Run the Validation Commands against rebuilt extensions.
5. Commit only the files listed above, then close with `parrot sdd task close TASK-1023 parsers-abstract-fixes verified`.

---

## Completion Note


- Task: TASK-1023
- Feature: parsers-abstract-fixes
- Implementation SHA: e60cc5028e9a64776fa02534a0b5438d41f32172
- Closed at (UTC): 2026-12-30T00:09:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 102s · Tokens: 71438 total |
