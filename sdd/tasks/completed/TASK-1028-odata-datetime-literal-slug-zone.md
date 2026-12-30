# TASK-1028: Express OData datetime filter literals in the slug's time zone

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-984, TASK-985, TASK-1025
**Assigned-to**: unassigned
**Discovered-from**: `issue:00a76d1f97c6`

---

## Context

Spec §3 Module 2 (query-option parser). A `$filter` datetime literal is passed to the IR with the offset the client
wrote (`2022-08-17T05:10:00Z`). On output, `querysource/odata/payload.py:109-127` reads a naive timestamp as local time
of the slug's declared zone (`odata.timezone`). PostgreSQL drops the offset of a literal compared with a
`timestamp without time zone` column, so for a slug whose zone is not UTC the filter compares the client's wall-clock
digits with the column's local wall-clock digits: rows shifted by the zone offset are returned or missed.

The virtual `<partition>_date` rewrite already avoids this: it emits each bound as local midnight in the slug's zone,
offset included (`parser.py:71-72`). This task makes plain datetime literals follow the same rule. The literal stays
the same instant, so a `timestamptz` column and aware rows see no change; a
`timestamp` column now receives the slug-local wall-clock time, which is what it stores.

This behaviour was derived from the code and from PostgreSQL's documented literal coercion; it was not reproduced
against a database.

## Scope

- In `_ToIR.literal`, convert a `DATETIMEOFFSET` token to the slug's zone and emit its ISO text with that zone's offset.
- Update the tests and the corpus entry that expect the client's original text.
- Add a test with a non-UTC slug zone, including a literal on a daylight-saving boundary date.

- Carry the slug zone through the OData residual plan. Interpret naive datetime values in that zone
  for scalar, list and nested filters. Preserve aware instants, date-only comparisons and default QSURL UTC.

**NOT in scope**:
- `_partition_comparison` (already emits slug-zone bounds), `querysource/odata/schema.py`, `querysource/odata/edm.py`,
  `querysource/odata/payload.py`, `querysource/qsurl/translate.py`.
- Telling `timestamp` from `timestamptz` columns: no new field on `EdmProperty` or `EntitySchema`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/parser.py` | MODIFY | `_ToIR.literal`: datetime literal in the slug's zone |
| `tests/odata/test_parser.py` | MODIFY | adjust `test_date_literals_dtype`, add the non-UTC test |
| `tests/odata/corpus.json` | MODIFY | expected value of the `created_at lt 2022-08-17T05:10:00-03:30` case |
| `querysource/handlers/odata.py` | MODIFY | Attach the zone to residual filters |
| `querysource/qsurl/plan.py` | MODIFY | Default naive zone to UTC |
| `querysource/qsurl/residual.py` | MODIFY | Evaluate timestamps in the declared zone |
| `tests/handlers/test_odata_service.py` | MODIFY | Exercise OData residuals |
| `tests/qsurl/test_residual.py` | MODIFY | Verify zone and UTC behavior |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from datetime import date, datetime, time, timedelta  # verified: querysource/odata/parser.py:6
from zoneinfo import ZoneInfo  # verified: querysource/odata/parser.py:8
from querysource.odata.parser import parse_filter, parse_query_options  # verified: tests/odata/test_parser.py:10
from querysource.odata.schema import EdmProperty, EntitySchema  # verified: tests/odata/test_parser.py:11
```

### Existing Signatures to Use
```python
# querysource/odata/parser.py:84
class _ToIR(Transformer):
    def __init__(self, schema: EntitySchema) -> None:  # line 87; sets self.schema (line 89)
    def literal(self, children: list[Token]) -> _Literal:  # line 131
        # line 152-154:
        #     case "DATETIMEOFFSET":
        #         datetime.fromisoformat(text)
        #         return text, "datetime"

# querysource/odata/schema.py:57
class EntitySchema(BaseModel, frozen=True):
    timezone: str = "UTC"  # line 66; validated with ZoneInfo() in build_schema (schema.py:161-165)

# querysource/odata/grammar.lark:44 — a DATETIMEOFFSET token always ends in `Z` or a numeric offset,
# so datetime.fromisoformat(text) is always timezone-aware (Python 3.11 accepts the `Z` suffix).

# tests/odata/test_parser.py:18 — fixture `schema` (zone UTC, property `created_at` Edm.DateTimeOffset);
# tests build another zone with `schema.model_copy(update={"timezone": "America/New_York"})` (line 96).
```

### Does NOT Exist
- ~~`EdmProperty.naive`~~ / ~~`EdmProperty.source_type`~~ / ~~`EdmProperty.tz_aware`~~ — a property does not record
  whether its column carries a zone; do not add such a field.
- ~~`EntitySchema.zone`~~ / ~~`EntitySchema.tzinfo`~~ — the only zone attribute is the string `timezone`.
- ~~a `"tz"` key on an IR leaf~~ — leaves carry `column`, `expression`, `value`, `dtype` only (`_leaf`, parser.py:50).
- ~~`pytz`~~ — use `zoneinfo.ZoneInfo`, already imported.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/handlers/odata.py", "action": "MODIFY"},
    {"path": "querysource/qsurl/plan.py", "action": "MODIFY"},
    {"path": "querysource/qsurl/residual.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_service.py", "action": "MODIFY"},
    {"path": "tests/qsurl/test_residual.py", "action": "MODIFY"},
    {"path": "querysource/odata/parser.py", "action": "MODIFY"},
    {"path": "tests/odata/test_parser.py", "action": "MODIFY"},
    {"path": "tests/odata/corpus.json", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/odata/parser.py#_ToIR.literal"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Change only the `DATETIMEOFFSET` case. `DATE` literals keep their text.
- The emitted value is `datetime.isoformat()` of the converted instant: a UTC slug now gives `+00:00` where the
  client wrote `Z`, and always includes seconds. Both forms are the same instant; the tests are updated to match.
- A malformed literal must still raise `ValueError` from `fromisoformat` (the caller turns it into a `parse` error).

---

## Implementation Blueprint

### Steps (in order)
1. Replace the two-line body of the `DATETIMEOFFSET` case — *why*: converting where the token is read covers
   comparisons, `in (...)` lists and collapsed `or` chains at once, because all of them receive this literal.
2. Update `test_date_literals_dtype` and the corpus case — *why*: they assert the client's original text, which is no
   longer what the IR carries.
3. Add `test_datetime_literal_in_slug_zone` — *why*: the defect only shows with a zone other than UTC, which no
   current test of plain literals uses.

### `querysource/odata/parser.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'datetime.fromisoformat(text)' querysource/odata/parser.py)
# REPLACE the two lines below `            case "DATETIMEOFFSET":` (verified: querysource/odata/parser.py:152-154)
#     datetime.fromisoformat(text)
#     return text, "datetime"
# WITH:
                # Same instant, written in the slug's zone: a column without a zone drops the offset
                # and must then be left with the slug's local wall-clock time.
                moment = datetime.fromisoformat(text).astimezone(ZoneInfo(self.schema.timezone))
                return moment.isoformat(), "datetime"
```
Also change the method docstring (line 132) to: `"""Convert literal tokens; datetimes are written in the slug's zone."""`
**Why**: `astimezone` keeps the instant and changes only its written form, so zone-aware columns and the UTC-based
in-memory evaluator are unaffected. The offset stays in the text, matching what `_partition_comparison` emits.

### `tests/odata/corpus.json` (MODIFY)
Update the fractional UTC case to canonical ISO text as well.
```json
// occurrences: 1 (verified: grep -c '"filter": "created_at lt 2022-08-17T05:10:00-03:30"' tests/odata/corpus.json; line 57)
// On the next line (58) replace the expected value "2022-08-17T05:10:00-03:30" with "2022-08-17T08:40:00+00:00".
// Do not copy this comment into the file: JSON has no comments.
```
**Why**: the fixture schema is in UTC; 05:10 at −03:30 is 08:40 UTC.

### `tests/odata/test_parser.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_date_literals_dtype' tests/odata/test_parser.py; lines 64-72)
# REPLACE the parametrize list and the test with:
@pytest.mark.parametrize(
    ("literal", "value", "dtype"),
    [
        ("2022-08-17", "2022-08-17", "date"),
        ("2022-08-17T05:10:00Z", "2022-08-17T05:10:00+00:00", "datetime"),
        ("2022-08-17T05:10:00+03:30", "2022-08-17T01:40:00+00:00", "datetime"),
    ],
)
def test_date_literals_dtype(schema: EntitySchema, literal: str, value: str, dtype: str) -> None:
    """Keep date text; write a datetime as the same instant in the slug's zone (UTC here)."""
    assert parse_filter(schema, f"created_at eq {literal}") == {
        "and": [{"column": "created_at", "expression": "==", "value": value, "dtype": dtype}]
    }


# INSERT directly after it:
@pytest.mark.parametrize(
    ("literal", "value"),
    [
        ("2024-01-15T12:00:00Z", "2024-01-15T07:00:00-05:00"),
        ("2024-07-15T12:00:00Z", "2024-07-15T08:00:00-04:00"),
        ("2024-03-10T07:30:00Z", "2024-03-10T03:30:00-04:00"),
        ("2024-01-15T12:00:00.250+02:00", "2024-01-15T05:00:00.250000-05:00"),
    ],
)
def test_datetime_literal_in_slug_zone(schema: EntitySchema, literal: str, value: str) -> None:
    """A datetime literal reaches the IR as local time of the slug's zone, across daylight saving."""
    local = schema.model_copy(update={"timezone": "America/New_York"})
    assert parse_filter(local, f"created_at ge {literal}") == {
        "and": [{"column": "created_at", "expression": ">=", "value": value, "dtype": "datetime"}]
    }
    # FILL IN: assert that `created_at in (<literal>, <literal>)` yields one "==" leaf whose list holds the
    # converted value twice — bounded by AC-3 (membership uses the same conversion).
```
**Why**: the three expected values of `test_date_literals_dtype` and the four of the new test were computed from the
zone rules (New York is −05:00 in January, −04:00 in July and after 07:00 UTC on 2024-03-10). If one fails, the
implementation is wrong, not the expected value — do not edit the expectations to match the output.

### FILL IN checklist
- [ ] `test_parser.py::test_datetime_literal_in_slug_zone` — the membership assertion; bounded by AC-3.

---

## Acceptance Criteria

- [ ] AC-1: with a UTC slug, `created_at eq 2022-08-17T05:10:00+03:30` yields the value `2022-08-17T01:40:00+00:00`.
- [ ] AC-2: with an `America/New_York` slug, `created_at ge 2024-01-15T12:00:00Z` yields
      `2024-01-15T07:00:00-05:00`, and the July and 10 March literals yield the `-04:00` values of the test.
- [ ] AC-3: `in (...)` and an `or` chain of `eq` on a datetime property carry converted values.
- [ ] AC-4: `test_partition_date_rewrite` passes unchanged.
- [ ] AC-5: Residual comparisons match naive local and offset-aware rows by instant, including DST.
- [ ] AC-6: Run Ruff on all listed Python files. Record any database validation limitations.

---

## Validation Commands

- `pytest tests/odata/test_parser.py -q`
- `pytest tests/odata/test_sql_rendering.py -q`
- `pytest tests/handlers/test_odata_service.py tests/qsurl/test_residual.py tests/qsurl/test_qs_residual.py -q`

---

## Agent Instructions

Work in the FEAT-188 worktree, run the validation commands and commit only listed files.
Record semantic review and finalize with verified evidence using `parrot sdd task finalize`.

---

## Completion Note


- Task: TASK-1028
- Feature: querysource-powerbi
- Implementation SHA: 1e1a8d67035f60c4bf8b9ef0046374e8467e5939
- Closed at (UTC): 2026-12-30T02:03:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | The handler and SQL dispatch were exercised with stubbed providers. No live database was used. Thirteen focused cases failed before implementation and passed afterward. |
| reuse | Reused _ToIR.literal, EntitySchema.timezone, ResidualPlan, the recursive evaluator and existing UTC literal conversion. |
| tests | 50 passed, 0 skipped, 264 passed, 0 skipped. Ruff passed on changed Python files. |
