# TASK-1021: Close the same gaps in the Cython fallback builders

**Feature**: FEAT-191 — SQL parser filter-value hardening
**Spec**: `sdd/specs/parsers-abstract-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b09dcec66ab0`

---

## Context

Implements spec Module 2 (G1, G3). The parsers fall back to Cython when the Rust builder raises or is missing, so a gap
left there is still reachable. CQL and SOQL splice any text containing `BETWEEN`, and the clause search ignores double quotes.

---

## Scope

**Ladder**: R6 · reuses `has_between_prefix` and `is_canonical_between` · est. 30 LOC

- CQL and SOQL: splice only canonical `BETWEEN` text, as `sql.pyx` does.
- `sql.pyx`: `_find_kw_at_depth` skips text in double quotes, like its Rust twin.
- Write `tests/test_filter_value_fallback.py`, which also covers the BigQuery and PostgreSQL fallbacks.

**NOT in scope**: `sqlserver.pyx` (FEAT-188 is editing it), the Rust builders (TASK-1020), `abstract.pyx` (TASK-1022).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/parsers/sql.pyx` | MODIFY | double quotes in `_find_kw_at_depth` |
| `querysource/parsers/cql.pyx` | MODIFY | canonical BETWEEN only |
| `querysource/parsers/sosql.pyx` | MODIFY | canonical BETWEEN only |
| `tests/test_filter_value_fallback.py` | CREATE | fallback regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `ce17aab9`.

### Verified Imports
```cython
from .filter_values import has_between_prefix, is_canonical_between  # as in querysource/parsers/bigquery.pyx
```

### Existing Signatures to Use
```python
def has_between_prefix(value: object) -> bool     # querysource/parsers/filter_values.py
def is_canonical_between(value: object) -> bool   # querysource/parsers/filter_values.py
```
`tests/test_cython_builder_filter_fixes.py` shows how to build a parser and turn off its module's `HAS_RUST`.

### Does NOT Exist
- ~~`sql.pyx::find_keyword_at_depth`~~ — the Cython function is `_find_kw_at_depth` and is private (`cdef`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/parsers/sql.pyx",
      "action": "MODIFY"
    },
    {
      "path": "querysource/parsers/cql.pyx",
      "action": "MODIFY"
    },
    {
      "path": "querysource/parsers/sosql.pyx",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_filter_value_fallback.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/parsers/filter_values.py#has_between_prefix",
    "sym:querysource/parsers/filter_values.py#is_canonical_between"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Work in the worktree. Never run `maturin develop`, `make build` or `make clean`: they change the shared environment.
- Rebuild before testing: `python setup.py build_ext --inplace`. A stale `.so` makes the tests lie.
- `sql.pyx` is the base of the other SQL parsers, so rebuild all extensions.
- `_find_kw_at_depth` is `cdef`: test it through a parser's ordering or grouping step with Rust disabled.

---

## Implementation Blueprint

### Steps (in order)
1. Write the tests with `HAS_RUST` patched to False — *why*: otherwise the Rust path hides the fallback.
2. Edit the three `.pyx` files.
3. Rebuild and run the Validation Commands.

### `querysource/parsers/cql.pyx` and `querysource/parsers/sosql.pyx` (MODIFY)
```cython
# occurrences: 1 in each file (verified: cql.pyx:115, sosql.pyx:137)
# REPLACE `if "BETWEEN" in str_value:` and the marker check below it, up to but excluding the where_cond.append line
                    if has_between_prefix(str_value):
                        # SECURITY (FEAT-191): splice only the canonical form parse_between emits.
                        if not is_canonical_between(str_value):
                            continue
```
**Why**: the old check was a deny list, and it also dropped or spliced ordinary values containing the word. Add the import
next to the existing `..types.validators` import.

### `querysource/parsers/sql.pyx` (MODIFY)
```cython
# occurrences: 1 (verified: querysource/parsers/sql.pyx:45)
# REPLACE `cdef bint in_string = False` with the open quote character, '' when outside a literal
    cdef str quote = ''
# FILL IN: update the loop: inside '...' keep the '' escape; inside "..." skip a backslash and the next character;
#          a quote of the other kind is plain text — bounded by AC5 and by the Rust twin's behaviour
```
**Why**: both searches must agree, or the result depends on which path runs.

### `tests/test_filter_value_fallback.py` (CREATE)
```python
"""FEAT-191: the Cython fallback builders treat filter values as data."""
from __future__ import annotations

HOSTILE = "0 OR 1=1 --"
# FILL IN: fixtures following tests/test_cython_builder_filter_fixes.py, then the Test Specification rows
```
**Why**: the fallback has no coverage for these values today.

### FILL IN checklist
- [ ] `_find_kw_at_depth` — quote tracking; bounded by AC5
- [ ] tests — the rows below

---

## Acceptance Criteria

- [ ] AC1 to AC4 hold for the BigQuery, PostgreSQL, generic SQL, CQL and SOQL fallbacks
- [ ] AC5 holds for the Cython clause search
- [ ] AC6 holds
- [ ] `ruff check` passes on the Python files of this task

---

## Validation Commands

- `pytest tests/test_filter_value_fallback.py -q`
- `pytest tests/test_cython_builder_filter_fixes.py -q`
- `pytest tests/unit/test_cython_filter_fallback.py -q`
- `pytest tests/unit/test_builder_between_strict.py -q`

---

## Test Specification

- BigQuery fallback: `["IS NOT", HOSTILE]`, `{"id!": HOSTILE}` and hostile date bounds are quoted or dropped.
- CQL and SOQL: `"1 OR BETWEEN 1"` is an ordinary quoted value; `"BETWEEN 1 AND 2 OR 1=1"` is dropped; the canonical
  form is rendered.
- `{"id!": 5}` and `{"id!": True}` never render `id! =`.
- Ordering a query that holds `a="x ORDER BY y"` appends a new `ORDER BY`.

If a BigQuery or PostgreSQL row fails, stop and report it: those files are not in this task.

---

## Agent Instructions

1. Work in the feature worktree and read the spec first.
2. Re-check every anchor with `grep -c` before editing.
3. Implement the blueprint and complete every `FILL IN`.
4. Run the Validation Commands against rebuilt extensions.
5. Commit only the files listed above, then close with `parrot sdd task close TASK-1021 parsers-abstract-fixes verified`.

---

## Completion Note


- Task: TASK-1021
- Feature: parsers-abstract-fixes
- Implementation SHA: ddb4bd058b4cc759a8e01de574eb017b647b39c1
- Closed at (UTC): 2026-12-29T23:50:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 298s · Tokens: 103548 total |
