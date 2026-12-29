# TASK-989: Range pushdown capability for PostgreSQL and BigQuery

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8 (AC5). Today two comparisons on one column push only the first and send the second to memory, which also disables window pushdown. Incremental refresh sends exactly that shape (`c ge A and c lt B`). This task merges both bounds into one comparison dict for providers that declare the new provider-only capability `range`.

---

## Scope

- Add `RANGE = "range"` and `PROVIDER_ONLY` to `querysource/qsurl/capabilities.py`; `validate` accepts `ALL ∪ PROVIDER_ONLY`. `ALL`, `BASE` and the IR `requires` vocabulary do not change.
- In `_split_filter`, merge a second pushable comparison on a column whose pushed value is already a comparison dict bounding the opposite direction, only when `caps.RANGE` is declared.
- Declare `RANGE` on `pgProvider` and `bigqueryProvider` after confirming both parsers render a two-key comparison dict.
- Tests: `test_range_merge`, `test_range_enables_window_pushdown` (`tests/qsurl/test_translate.py`), `test_range_is_provider_only` (`tests/qsurl/test_core.py`), updated expectations in `tests/qsurl/test_provider_capabilities.py`.

**NOT in scope**: the Rust parser and its `Feature` enum, mysql/sqlserver providers, OData code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/qsurl/capabilities.py` | MODIFY | RANGE token and validate |
| `querysource/qsurl/translate.py` | MODIFY | Merge in _split_filter |
| `querysource/providers/pg.py` | MODIFY | Declare RANGE |
| `querysource/providers/bigquery.py` | MODIFY | Declare RANGE |
| `tests/qsurl/test_translate.py` | MODIFY | Merge tests |
| `tests/qsurl/test_core.py` | MODIFY | Provider-only validation test |
| `tests/qsurl/test_provider_capabilities.py` | MODIFY | Expected sets for pg and bigquery |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from querysource.qsurl import capabilities as caps        # verified: querysource/qsurl/translate.py:8
from querysource.qsurl.translate import split             # verified: querysource/handlers/qsurl.py:14
```

### Existing Signatures to Use
```python
# querysource/qsurl/capabilities.py
DISTINCT = "distinct"                                                     # line 22
ALL: tuple[str, ...] = (SELECT, ..., DISTINCT)                            # lines 24-27 (Rust declaration order — do not touch)
BASE: frozenset[str] = frozenset({SELECT, FILTER, IN_LIST, NULL_CHECK})   # line 28
def validate(caps: frozenset[str]) -> frozenset[str]:                     # line 32 ; "unknown = caps - set(ALL)" at line 44

# querysource/qsurl/translate.py
_CMP = ("<", "<=", ">", ">=")                                             # line 13
def _leaf_pushdown(leaf: dict, capabilities: frozenset[str]) -> tuple[str, object] | None:   # line 20 ; comparison -> (col, {expr: value})
def _split_filter(node: dict | None, capabilities: frozenset[str]) -> tuple[dict, dict | None]:  # line 76
    # lines 91-97:  if result is not None: key, value = result ; if key not in pushed: pushed[key] = value ; continue
    #               residual.append(child)   # unpushable leaf, or duplicate pushdown key
def split(ir, capabilities, *, residual_scan=True) -> tuple[dict, ResidualPlan]:   # line 136 ; window pushed only when residual_filter is None

# querysource/parsers/filter_values.py:96
def is_comparison_dict(value: dict) -> bool:        # all keys in COMPARISON_OPERATORS — multi-key dicts accepted
# querysource/providers/pg.py:27 and querysource/providers/bigquery.py:28
capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH}
```

### Does NOT Exist
- ~~`caps.RANGE` / `caps.PROVIDER_ONLY`~~ — added here
- ~~a Rust `Feature::Range`~~ — do not add; `RANGE` never appears in the IR `requires`
- ~~range merge for equality or text leaves~~ — only the four comparison operators merge

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/qsurl/capabilities.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/qsurl/translate.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/pg.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/bigquery.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/qsurl/test_translate.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/qsurl/test_core.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/qsurl/test_provider_capabilities.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/qsurl/translate.py#_split_filter",
    "sym:querysource/qsurl/capabilities.py#validate"
  ]
}
```

---

## Implementation Notes

- Before declaring the capability, prove with a parser-level test that `{"created_at": {">=": a, "<": b}}` renders both bounds on the pgsql and bigquery parsers (pattern: `tests/test_bigquery_partial_matching.py`). If a parser renders only one bound, do not declare `RANGE` for that provider and report it in the Completion Note.
- The parsers are Cython: this task must not edit `.pyx` files, so no rebuild is needed.
- Merging must not mutate the leaf dicts of the IR: build a new dict.
- Same operator twice, or a direction conflict such as `>` and `>=` on one column, stays residual.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Add the token and extend `validate` — *why*: providers validate their declared set at import.
2. Change `_split_filter` — *why*: this is the single place duplicate keys are decided.
3. Write the parser-level proof test, then declare the capability on both providers.
4. Update the two exact-set expectations in `test_provider_capabilities.py`.

### `querysource/qsurl/capabilities.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^DISTINCT = "distinct"' querysource/qsurl/capabilities.py)
# AFTER — insert below `DISTINCT = "distinct"` (verified: querysource/qsurl/capabilities.py:22)
#: Provider-only: two comparison bounds on one column push down as one condition. Never in the IR.
RANGE = "range"

# AFTER — insert below `UNSUPPORTED_PHASE1: frozenset[str] = frozenset({FUNCTIONS, NAVIGATION})` (verified: capabilities.py:29, occurrences: 1)
PROVIDER_ONLY: frozenset[str] = frozenset({RANGE})

# occurrences: 1 (verified: grep -c 'unknown = caps - set(ALL)' querysource/qsurl/capabilities.py)
# REPLACE `    unknown = caps - set(ALL)` (verified: capabilities.py:44) WITH
    unknown = caps - set(ALL) - PROVIDER_ONLY
```
**Why**: `ALL` mirrors the Rust enum order and must not grow. Update the `validate` docstring to say "in `ALL` or `PROVIDER_ONLY`".

### `querysource/qsurl/translate.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if key not in pushed:' querysource/qsurl/translate.py — re-run; expected 1 at line 93)
# REPLACE lines 93-95 (`if key not in pushed:` / `pushed[key] = value` / `continue`) WITH
                if key not in pushed:
                    pushed[key] = value
                    continue
                if _mergeable_range(pushed[key], value, child, capabilities):
                    pushed[key] = {**pushed[key], **value}
                    continue

# AFTER — insert a new module-level function above `def _split_filter(` (verified: translate.py:76, occurrences: 1)
def _mergeable_range(current: object, new: object, leaf: dict, capabilities: frozenset[str]) -> bool:
    """True when `new` adds the opposite bound of a comparison already pushed for the same column."""
    if caps.RANGE not in capabilities or leaf.get("expression") not in _CMP:
        return False
    # FILL IN: both values are single-operator comparison dicts with keys in _CMP, the new operator is
    # absent from `current`, and the two operators point in opposite directions (one of "<","<=" and one
    # of ">",">=") — bounded by test_range_merge.
    raise NotImplementedError
```
**Why**: The merge is additive and guarded by the capability, so providers without `RANGE` behave exactly as before (existing `test_duplicate_key_goes_residual` must still pass).

### `querysource/providers/pg.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH}' querysource/providers/pg.py)
# REPLACE that line (verified: querysource/providers/pg.py:27) WITH
    capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH, qsurl_caps.RANGE}
```
**Why**: Only after the parser-level proof passes.

### `querysource/providers/bigquery.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH}' querysource/providers/bigquery.py)
# REPLACE that line (verified: querysource/providers/bigquery.py:28) WITH
    capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH, qsurl_caps.RANGE}
```
**Why**: Same rule as PostgreSQL. TASK-990 edits this file afterwards.

### FILL IN checklist
- [ ] `translate.py::_mergeable_range`
- [ ] parser-level proof test for both parsers
- [ ] test bodies in the three test files (anchors: `def test_duplicate_key_goes_residual():` at `test_translate.py:86`, `def test_all_is_rust_declaration_order():` at `test_core.py:13`, `def test_capability_sets(cls, expected, scan):` at `test_provider_capabilities.py:50` — re-count each with `grep -c` before inserting)

---

## Acceptance Criteria

- [ ] With `RANGE`: `c >= a and c < b` gives `{"c": {">=": a, "<": b}}` pushed and no residual; `_limit`/`_offset` appear in the conditions when the sort is pushable.
- [ ] Without `RANGE` the second bound is residual, as today.
- [ ] `validate` accepts `range`, still rejects an unknown token; `ALL` is unchanged and ends in `DISTINCT`.
- [ ] Both parsers render both bounds (proof test).
- [ ] Every existing test in the three modified test files still passes.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/qsurl/test_translate.py -q`
- `pytest tests/qsurl/test_core.py -q`
- `pytest tests/qsurl/test_provider_capabilities.py -q`

---

## Test Specification

```python
# tests/qsurl/test_translate.py (append)
from querysource.qsurl import capabilities as caps
from querysource.qsurl.translate import split

PG = caps.BASE | {caps.ALIAS, caps.SORT, caps.LIMIT, caps.OFFSET, caps.TEXT_MATCH, caps.RANGE}

def _ir(**over):
    base = {"slug": "s", "fields": [], "filter": None, "sort": [], "limit": None, "offset": None, "distinct": False, "requires": []}
    return {**base, **over}

def test_range_merge():
    flt = {"and": [{"column": "c", "expression": ">=", "value": 1}, {"column": "c", "expression": "<", "value": 9}]}
    conditions, plan = split(_ir(filter=flt), PG)
    assert conditions["filter"]["c"] == {">=": 1, "<": 9}   # adapt the key path to split()'s real output shape
    assert plan.is_empty()

# also: test_range_not_merged_without_capability, test_range_same_direction_stays_residual,
# test_range_enables_window_pushdown ; tests/qsurl/test_core.py::test_range_is_provider_only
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
   `parrot sdd task close TASK-989 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-989
- Feature: querysource-powerbi
- Implementation SHA: 67b6be25213ca748dcd5b9f127a64163a37f056f
- Closed at (UTC): 2026-12-29T14:11:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | only the 2 failures and 8 errors of issue:3b86ce370b7e remain; task tier 51 passed |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 158s · Tokens: n/a |
