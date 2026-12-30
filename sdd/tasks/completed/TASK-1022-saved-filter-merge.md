# TASK-1022: Always apply the saved filter and refuse unfaithful placeholder filters

**Feature**: FEAT-191 — SQL parser filter-value hardening
**Spec**: `sdd/specs/parsers-abstract-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b09dcec66ab0`

---

## Context

Implements spec Module 3 (G4, G5). Any caller filter replaces `definition.filtering` today, so a restriction saved with a
slug disappears. A filter on a template placeholder also loses its operator, or puts a Python dict in the SQL.
The user decided on 2026-12-29 that the saved filter always applies and that a conflict is an error.

---

## Scope

**Ladder**: R7 · reuses `base_key` and `template_fields` · est. 60 LOC

- `_query_filter_sync`: AND `definition.filtering` with the caller's `where_cond` or `filter`.
- Raise `ParserError` when a caller filter uses a saved-filter column, by any route: `filter`, `where_cond`,
  `filter_options` or a top-level condition, with or without a key suffix.
- `set_conditions`: raise `ParserError` for a filter on a placeholder column that has a key suffix, is a dict, or is a
  list headed by an operator.
- Write `tests/test_saved_filter_merge.py`.

**NOT in scope**: the order of `_user_filter_sync` (it still runs last and wins), the `literal` type, OData.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/parsers/abstract.pyx` | MODIFY | merge, conflict check, placeholder check |
| `querysource/parsers/abstract.pxd` | MODIFY | new attribute; `except *` on `_query_filter_sync` |
| `tests/test_saved_filter_merge.py` | CREATE | regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `ce17aab9`.

### Verified Imports
```python
from querysource.exceptions import ParserError, UserFilterDenied
from querysource.models import QueryModel, QueryObject
from querysource.parsers.pgsql import pgSQLParser
from querysource.parsers.bigquery import BigQueryParser
```
`abstract.pyx` already imports `ParserError`, `base_key` and `template_fields`.

### Existing Signatures to Use
```cython
cdef void _query_filter_sync(self)                      # abstract.pyx:324
cpdef void _user_filter_sync(self) except *             # abstract.pyx:350, builds a new dict; predicates win
cpdef str filtering_options(self, str sentence)         # abstract.pyx:500, merges filter_options into filter
async def set_conditions(self, conditions, connection)  # abstract.pyx:584
cdef public set _typed_filter_keys                      # abstract.pxd, initialised at abstract.pyx:110
```

### Does NOT Exist
- ~~`QueryModel.filter`~~ — the saved filter is `QueryModel.filtering`
- ~~`self._saved_filter_keys`~~ — this task adds it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/parsers/abstract.pyx",
      "action": "MODIFY"
    },
    {
      "path": "querysource/parsers/abstract.pxd",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_saved_filter_merge.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/models.py#QueryModel"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Work in the worktree. Never run `maturin develop`, `make build` or `make clean`: they change the shared environment.
- Rebuild before testing: `python setup.py build_ext --inplace`. A stale `.so` makes the tests lie.
- `abstract.pxd` is cimported by every parser, so rebuild all extensions.
- `definition.filtering` may be a cached object. Never mutate it; build a new dict.
- `set_options` merges `definition.conditions` (the slug author's values) with the caller's top-level conditions. Only the
  caller's may conflict, so check them before that merge.
- `definition` may be None, or an object without `filtering`.
- Name the column in the error message, never its value.

---

## Implementation Blueprint

### Steps (in order)
1. Write the tests.
2. Add the attribute, then edit `_query_filter_sync` — *why*: later checks need the saved keys.
3. Add the conflict and placeholder checks, rebuild, and run the Validation Commands.

### `querysource/parsers/abstract.pxd` (MODIFY)
```cython
# occurrences: 1 each
# AFTER — insert below `cdef public set _typed_filter_keys`
    cdef public frozenset _saved_filter_keys
# REPLACE `cdef void _query_filter_sync(self)`
    cdef void _query_filter_sync(self) except *
```

### `querysource/parsers/abstract.pyx` (MODIFY)
```cython
# AFTER — insert below the initialisation of self._typed_filter_keys (:110)
        self._saved_filter_keys = frozenset()

# occurrences: 1 (verified: :324)
# REPLACE the body of `cdef void _query_filter_sync(self):`; keep how `where_cond` and `filter` are popped today
    cdef void _query_filter_sync(self) except *:
        """AND the caller's filter with ``definition.filtering`` (FEAT-191).

        Raises ParserError when both use the same base column.
        """
        # FILL IN: read the caller filter as today, read `filtering` (None or missing -> {}), set
        #          self._saved_filter_keys from base_key() of its keys, call self._refuse_saved(caller),
        #          then self.filter = {**saved, **caller} — bounded by AC7 and AC8

# FILL IN: a private helper `_refuse_saved(self, keys)` that raises
#          ParserError(f"filter on '{column}' conflicts with the saved filter of this query") for a base key in
#          self._saved_filter_keys. Call it for the caller filter, for filter_options, and for the caller's
#          top-level conditions in set_options before definition.conditions is merged — bounded by AC8

# occurrences: 1 (verified: :590). In set_conditions, for `name in explicit` with `base in fields`
# FILL IN: raise ParserError(f"filter on '{base}' cannot be applied to a template placeholder") when `name != base`,
#          when the value is a dict, or when it is a list whose first item is an operator
#          (< > >= <= <> != IS, IS NOT); a scalar or a plain list keeps today's path — bounded by AC9
```
**Why this shape**: the merge happens before `_user_filter_sync`, so per-user predicates still win. `except *` is needed so
the error leaves the `cdef void` method instead of being swallowed.

### `tests/test_saved_filter_merge.py` (CREATE)
```python
"""FEAT-191: the saved filter of a query always applies."""
from __future__ import annotations

from querysource.models import QueryModel


def _definition(**over: object) -> QueryModel:
    """A slug that is restricted to one organisation."""
    values = {
        "query_slug": "s",
        "query_raw": "SELECT * FROM t {where_cond}",
        "filtering": {"org": "7"},
        "cond_definition": {},
        **over,
    }
    return QueryModel(**values)

# FILL IN: build each parser with definition and conditions, await set_options() and build_query(), assert the SQL.
#          Stub Redis as the existing parser tests do.
```

### FILL IN checklist
- [ ] `_query_filter_sync` — merge; bounded by AC7
- [ ] `_refuse_saved` and its three calls; bounded by AC8
- [ ] placeholder check; bounded by AC9
- [ ] tests — the rows below

---

## Acceptance Criteria

- [ ] AC7, AC8 and AC9 of the spec
- [ ] `definition.filtering` is not mutated
- [ ] `ruff check` passes on the Python files of this task

---

## Validation Commands

- `pytest tests/test_saved_filter_merge.py -q`
- `pytest tests/test_sql_parser_user_filter.py -q`
- `pytest tests/test_dialect_typed_filters.py -q`
- `pytest tests/test_sql_parser_combinations.py -q`
- `pytest tests/test_qs_user_filtering.py -q`

---

## Test Specification

- PostgreSQL and BigQuery: filter `{"n": "1"}` renders both `org` and `n`; no caller filter renders `org` only.
- Conflict: `{"org": "9"}`, `{"org!": "9"}`, `{"org": {"<": 9}}`, `where_cond`, `filter_options` and a top-level `org=9`,
  the last one also with `org` in `cond_definition`: each raises `ParserError`.
- `definition.conditions` holding `org` does not raise.
- Per-user predicates still replace the same key.
- Placeholder `a = {a}`: `{"a": "x"}` substitutes; `{"a!": "5"}`, `{"a": {"<": 5}}` and `{"a": ["<", "x"]}` raise.
- If an existing test expects a caller filter to replace the saved one, report it in the Completion Note.

---

## Agent Instructions

1. Work in the feature worktree and read the spec first.
2. Re-check every anchor with `grep -c` before editing.
3. Implement the blueprint and complete every `FILL IN`.
4. Run the Validation Commands against rebuilt extensions.
5. Commit only the files listed above, then close with `parrot sdd task close TASK-1022 parsers-abstract-fixes verified`.

---

## Completion Note


- Task: TASK-1022
- Feature: parsers-abstract-fixes
- Implementation SHA: 6926f242c518fdb0293c0f3cd1c05f2a8bbe7d56
- Closed at (UTC): 2026-12-30T00:06:52+00:00
- Fix commits: 6926f242c518fdb0293c0f3cd1c05f2a8bbe7d56

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_feedback | coder-feedback:60c89e5b454850fcc142163c - non-mapping saved filter now refused (test_non_mapping_saved_filter_is_refused) |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 · Duration: 768s · Tokens: n/a |
