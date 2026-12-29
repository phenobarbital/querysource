# TASK-983: Edm type map and value normalisation

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-981
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. Maps provider type names to Edm primitive types for `$metadata` and turns Python values into JSON-ready values for the payload (AC11).

---

## Scope

- Implement `edm_type(source_type)` with the type table of spec §3 Module 3.
- Implement `normalize_value(value, edm, *, tz)`.
- Tests `test_edm_type_table` and `test_normalize_value`.

**NOT in scope**: CSDL generation (TASK-986), virtual properties (TASK-987).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/edm.py` | CREATE | Type map and normaliser |
| `tests/odata/test_edm.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
import base64, json, math                          # standard library
from datetime import date, datetime, time, timezone, tzinfo
from decimal import Decimal
from typing import Any
from uuid import UUID
```

### Existing Signatures to Use
```python
# Provider type names come from pgProvider.describe_columns: a.type.name   (verified: querysource/providers/pg.py:64-89)
#   e.g. "int4", "timestamptz", "numeric". BigQuery names (TASK-990): "INT64", "NUMERIC", "TIMESTAMP", ...
# No existing function is called by this module.
```

### Does NOT Exist
- ~~an existing Edm or OData type map in QuerySource~~ — created here
- ~~pandas types here~~ — rows arrive as plain dicts (`output_format="iter"`); handle `float("nan")` and `None` only
- ~~`orjson` requirement~~ — use the standard `json` module for JSON text of dict/list

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/edm.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/test_edm.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Lower-case and strip the source name before lookup; strip a trailing `[]` (arrays) → `Edm.String`.
- Naive `datetime` is interpreted in `tz`, converted to UTC and emitted as ISO text ending in `Z`; aware ones are converted to UTC.
- `Decimal` stays a `Decimal` (never `float`): return it unchanged unless it is not finite (→ `None`). `payload.json_response` (TASK-987) renders it as a plain-notation JSON number.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Write the table as one dict constant — *why*: the test iterates every row of the spec table.
2. Write `normalize_value` as a chain of `isinstance` checks ordered datetime before date — *why*: `datetime` is a subclass of `date`.

### `querysource/odata/edm.py` (CREATE)
```python
"""Source type names to Edm primitive types, and JSON-ready value normalisation."""
from __future__ import annotations

import base64
import json
import math
from datetime import date, datetime, time, timezone, tzinfo
from decimal import Decimal
from typing import Any
from uuid import UUID

EDM_STRING = "Edm.String"
EDM_TYPES: dict[str, str] = {
    "int2": "Edm.Int16", "smallint": "Edm.Int16",
    "int4": "Edm.Int32", "integer": "Edm.Int32", "int": "Edm.Int32",
    "int8": "Edm.Int64", "bigint": "Edm.Int64", "int64": "Edm.Int64",
    "float4": "Edm.Double", "float8": "Edm.Double", "float": "Edm.Double",
    "float64": "Edm.Double", "double precision": "Edm.Double",
    "numeric": "Edm.Decimal", "decimal": "Edm.Decimal", "bignumeric": "Edm.Decimal", "money": "Edm.Decimal",
    "bool": "Edm.Boolean", "boolean": "Edm.Boolean",
    "date": "Edm.Date",
    "timestamp": "Edm.DateTimeOffset", "timestamptz": "Edm.DateTimeOffset", "datetime": "Edm.DateTimeOffset",
    "time": "Edm.TimeOfDay", "timetz": "Edm.TimeOfDay",
    "uuid": "Edm.Guid",
    "bytea": "Edm.Binary", "bytes": "Edm.Binary",
}


def edm_type(source_type: str | None) -> str:
    """Map a provider type name to an Edm primitive type; None or unknown gives Edm.String."""
    if not source_type:
        return EDM_STRING
    return EDM_TYPES.get(source_type.strip().lower(), EDM_STRING)


def normalize_value(value: Any, edm: str, *, tz: tzinfo = timezone.utc) -> Any:
    """Return a JSON-ready value for the Edm type.

    Args:
        value: Raw value from a result row.
        edm: Edm type of the property.
        tz: Zone in which a naive datetime is interpreted.

    Returns:
        None for None/NaN; ISO text for dates and times; Decimal in plain notation; JSON text for
        dict and list; base64url text for bytes; the value unchanged otherwise.
    """
    # FILL IN: implement in this order — None/NaN, datetime (before date), date, time, Decimal,
    # UUID, bytes, dict/list, everything else — bounded by AC11 and the Module 3 docstring.
    raise NotImplementedError
```
**Why**: The dict is the spec table verbatim. `EDM_TYPES` and `EDM_STRING` are imported by TASK-984; do not rename them.

### FILL IN checklist
- [ ] `edm.py::normalize_value` — the ordered branches
- [ ] `tests/odata/test_edm.py` — one parametrised case per table row plus the value cases

---

## Acceptance Criteria

- [ ] Every row of the spec type table maps as written; unknown and `None` map to `Edm.String`; lookup is case-insensitive.
- [ ] A naive datetime with `tz=Europe/Madrid` is emitted in UTC with `Z`.
- [ ] `Decimal("1E-7")` never renders with an exponent.
- [ ] `float("nan")` → `None`; a dict → JSON text; bytes → base64url.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_edm.py -q`

---

## Test Specification

```python
# tests/odata/test_edm.py
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import pytest
from querysource.odata.edm import EDM_TYPES, edm_type, normalize_value

@pytest.mark.parametrize("source,edm", sorted(EDM_TYPES.items()))
def test_edm_type_table(source, edm):
    assert edm_type(source.upper()) == edm

def test_unknown_is_string():
    assert edm_type("geometry") == "Edm.String" and edm_type(None) == "Edm.String"

def test_normalize_value():
    assert normalize_value(datetime(2026, 7, 1, 2, 0), "Edm.DateTimeOffset", tz=ZoneInfo("Europe/Madrid")) == "2026-07-01T00:00:00Z"
    assert "E" not in str(normalize_value(Decimal("1E-7"), "Edm.Decimal")).upper()
    assert normalize_value(float("nan"), "Edm.Double") is None
    assert normalize_value({"a": 1}, "Edm.String") == '{"a": 1}'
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
   `parrot sdd task close TASK-983 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-983
- Feature: querysource-powerbi
- Implementation SHA: 98d45b474020c69d11cddfd0421d9ad2308f508f
- Closed at (UTC): 2026-12-29T13:02:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | only the 2 failures and 8 errors of issue:3b86ce370b7e remain; task tier 30 passed |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 133s · Tokens: n/a |
