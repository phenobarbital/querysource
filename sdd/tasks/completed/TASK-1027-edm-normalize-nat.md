# TASK-1027: Emit null for pandas NaT in OData value normalisation

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-983, TASK-987, TASK-1019
**Assigned-to**: unassigned
**Discovered-from**: `issue:8e411f393aaf`

---

## Context

Spec §3 Module 3 (Edm type map) says NaN, NaT and None are emitted as `null`. `normalize_value` handles `None` and
non-finite floats, but `pandas.NaT` is an instance of `datetime.datetime`, so it enters the datetime branch and
`astimezone()` raises `ValueError: NaTType does not support astimezone`. A provider that returns a pandas frame with a
missing timestamp (BigQuery does, `factory='pandas'`) would fail the whole OData page.

## Scope

- In `normalize_value`, return `None` for a datetime-like value that is not equal to itself (NaT), before the time
  zone is attached.
- Add a test with `pandas.NaT` for `Edm.DateTimeOffset` and for `Edm.Date`.

- Skip timezone conversion for missing virtual partition timestamps before normalization.

**NOT in scope**: the BigQuery driver's own `normalize_value` in `querysource/interfaces/databases/bigquery.py`;
any change to `parse_timestamp` or to the Edm type table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/edm.py` | MODIFY | NaT guard in the datetime branch of `normalize_value` |
| `tests/odata/test_edm.py` | MODIFY | test for `pandas.NaT` |
| `querysource/odata/payload.py` | MODIFY | Guard virtual dates before zone conversion |
| `tests/odata/test_payload.py` | MODIFY | Cover missing and valid partition values |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from datetime import date, datetime, time, timezone, tzinfo  # verified: querysource/odata/edm.py:8
from querysource.odata.edm import EDM_TYPES, edm_type, normalize_value  # verified: tests/odata/test_edm.py:9
import pandas as pd  # test only; pandas is a project dependency (used in querysource/qsurl/residual.py)
```

### Existing Signatures to Use
```python
# querysource/odata/edm.py:66
def normalize_value(value: Any, edm: str, *, tz: tzinfo = timezone.utc) -> Any:
    # line 78-79: Edm.DateTimeOffset text goes through parse_timestamp first
    # line 80-83: None and non-finite floats return None
    # line 84:    if isinstance(value, datetime):
    # line 85-86:     naive values get tzinfo=tz
    # line 87:        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
```

Verified facts (Python 3.11, the project's pandas): `isinstance(pd.NaT, datetime)` is `True`; `pd.NaT != pd.NaT` is
`True`.

### Does NOT Exist
- ~~`querysource.odata.edm.is_null`~~ / ~~`is_nat`~~ — no helper exists; do not add one.
- ~~`import pandas` in `querysource/odata/edm.py`~~ — the module does not import pandas and must not start to:
  the guard uses self-inequality, which needs no import.
- ~~a top-level `if value != value: return None`~~ — do not write it outside the datetime branch:
  `Decimal("sNaN") != Decimal("sNaN")` raises `InvalidOperation`, and a numpy array gives an ambiguous truth value.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/odata/payload.py", "action": "MODIFY"},
    {"path": "tests/odata/test_payload.py", "action": "MODIFY"},
    {"path": "querysource/odata/edm.py", "action": "MODIFY"},
    {"path": "tests/odata/test_edm.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/odata/edm.py#normalize_value"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- No new import in `edm.py`. No new public symbol.
- The guard sits inside the existing `isinstance(value, datetime)` branch, as its first statement.
- Update the `Returns:` line of the docstring so it reads `None for None/NaN/NaT`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the NaT guard as the first statement of the datetime branch — *why*: NaT is a `datetime` instance, so this is
   the only branch it reaches, and guarding here keeps every other type on its current path.
2. Fix the docstring `Returns:` line — *why*: the documented contract must name NaT.
3. Add the test — *why*: nothing covers NaT today, which is how the defect got through TASK-983.

### `querysource/odata/edm.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if isinstance(value, datetime):' querysource/odata/edm.py)
# AFTER — insert below `    if isinstance(value, datetime):` (verified: querysource/odata/edm.py:84)
        if value != value:  # pandas NaT: a datetime instance that is not equal to itself
            return None
```
**Why**: self-inequality identifies NaT without importing pandas; real datetimes are always equal to themselves, so
their behaviour does not change.

### `tests/odata/test_edm.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_driver_values_stay_serialisable' tests/odata/test_edm.py)
# Append at the end of the file, after `test_driver_values_stay_serialisable`; add `import pandas as pd` to the
# third-party import group at the top (next to `import pytest`).
@pytest.mark.parametrize("edm", ["Edm.DateTimeOffset", "Edm.Date"])
def test_nat_is_null(edm: str) -> None:
    """A missing pandas timestamp is emitted as null instead of raising."""
    assert normalize_value(pd.NaT, edm) is None
```
**Why**: both Edm types can carry a NaT from a pandas frame; the value never depends on `edm` in that branch, and the
test pins that.

### FILL IN checklist
- [ ] none — the blocks above are the whole change; run the validation command.

---

## Acceptance Criteria

- [ ] A missing partition yields null with or without the physical timestamp selected. Valid rows survive.
- [ ] `normalize_value(pd.NaT, "Edm.DateTimeOffset")` and `normalize_value(pd.NaT, "Edm.Date")` return `None`.
- [ ] Every existing test in `tests/odata/test_edm.py` still passes.
- [ ] `ruff check querysource/odata/edm.py tests/odata/test_edm.py querysource/odata/payload.py tests/odata/test_payload.py` is clean.

---

## Validation Commands

- `pytest tests/odata/test_edm.py tests/odata/test_payload.py -q`

---

## Agent Instructions

Work in the FEAT-188 worktree, run the validation commands and commit only listed files.
Record semantic review and finalize with verified evidence using `parrot sdd task finalize`.

---

## Completion Note


- Task: TASK-1027
- Feature: querysource-powerbi
- Implementation SHA: 27a25c8c74451a8458812248a5125e84c20a808d
- Closed at (UTC): 2026-12-30T02:00:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Missing datetime values and their virtual dates serialize to null without dropping valid rows. Tested full and virtual-only selection. |
| reuse | Existing normalize_value and build_collection datetime branches, no runtime pandas import. |
| tests | 50 passed, 0 skipped. Ruff passed on changed Python files. |
