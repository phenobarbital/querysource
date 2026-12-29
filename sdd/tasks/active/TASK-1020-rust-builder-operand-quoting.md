# TASK-1020: Quote every filter operand in the Rust SQL builders

**Feature**: FEAT-191 — SQL parser filter-value hardening
**Spec**: `sdd/specs/parsers-abstract-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:72e7a820c7b7`
**Discovered-from**: `issue:b09dcec66ab0`

---

## Context

Implements spec Module 1 (G1, G2, G3). The BigQuery builder splices list operands, `col!` values and date bounds without
quotes, which is SQL injection. Every SQL builder also renders `id! = 5` for some negated numbers or booleans.

---

## Scope

**Ladder**: R6 · reuses `dict_operand` and `bq_quote_string` · est. 50 LOC

- BigQuery: quote the operand of `[operator, value]` lists, the bounds of date lists and the value of `col!`.
- BigQuery: after `IS` / `IS NOT` accept only `NULL`, `TRUE` and `FALSE`; otherwise drop the condition.
- All SQL builders: a `!` key with an integer, float or boolean renders `name != value`.
- `find_keyword_at_depth`: skip text in double quotes, including backslash escapes.
- Write `tests/test_filter_value_injection.py`.

**NOT in scope**: `mssql_parser.rs` and `sqlserver.pyx` (FEAT-188 is editing them), the Cython fallbacks (TASK-1021), removing the list operator syntax.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `rust/src/bigquery_parser.rs` | MODIFY | operands, bounds, negated scalars |
| `rust/src/filter_common.rs` | MODIFY | negated scalars (SQL Server, SOQL, CQL) |
| `rust/src/pgsql_parser.rs` | MODIFY | negated booleans |
| `rust/src/sql_parser.rs` | MODIFY | negated booleans and floats; double quotes in the clause search |
| `tests/test_filter_value_injection.py` | CREATE | regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `ce17aab9`.

### Verified Imports
```python
import pytest
from querysource.parsers import bigquery, pgsql, sql, sqlserver  # tests/test_rust_builder_filter_fixes.py:5
# module._rs is the compiled extension; module.HAS_RUST tells whether it loaded
```

### Existing Signatures to Use
```rust
fn dict_operand(v: &FilterValue) -> String            // bigquery_parser.rs:237, numbers bare, the rest quoted
pub fn bq_quote_string(value: &str) -> String         // validators.rs:250, null/NULL pass through
pub fn process_entry(entry: &FilterEntry) -> Option<String>  // filter_common.rs; `name` and `end` are in scope
fn find_keyword_at_depth(sql: &str, keyword: &str, target_depth: i32) -> Option<usize>  // sql_parser.rs:120
```
`_rs` exposes `bq_filter_conditions`, `pgsql_filter_conditions`, `filter_conditions`, `mssql_filter_conditions`,
`soql_filter_conditions`, `cql_filter_conditions` (all `(sql, filter, cond_definition)`), and `order_by(sql, list)`.

### Does NOT Exist
- ~~`filter_common::quote_operand`~~ — not a function
- ~~`FilterValue::Date`~~ — dates arrive as strings

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "rust/src/bigquery_parser.rs",
      "action": "MODIFY"
    },
    {
      "path": "rust/src/filter_common.rs",
      "action": "MODIFY"
    },
    {
      "path": "rust/src/pgsql_parser.rs",
      "action": "MODIFY"
    },
    {
      "path": "rust/src/sql_parser.rs",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_filter_value_injection.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:rust/src/bigquery_parser.rs#dict_operand",
    "sym:rust/src/bigquery_parser.rs#process_entry",
    "sym:rust/src/bigquery_parser.rs#process_list_value",
    "sym:rust/src/bigquery_parser.rs#process_str_value",
    "sym:rust/src/filter_common.rs#process_entry",
    "sym:rust/src/pgsql_parser.rs#process_entry",
    "sym:rust/src/sql_parser.rs#filter_conditions",
    "sym:rust/src/sql_parser.rs#find_keyword_at_depth"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Work in the worktree. Never run `maturin develop`, `make build` or `make clean`: they change the shared environment.
- Rebuild before testing. Rust: run the `_qs_parsers` half of the `stage-rust` recipe (`maturin build --release -i python
  --manifest-path rust/Cargo.toml --out target/wheels`, unzip the wheel into a temporary directory, copy
  `_qs_parsers*.so` to `querysource/qs_parsers/`). A stale `.so` makes the tests lie.
- Keep numbers bare on BigQuery (`id < 5`): it is strictly typed, so `INT64 < STRING` is an error.
- `["<=", "2020-01-01"]` changes from `<= 2020-01-01` (integer arithmetic) to `<= "2020-01-01"`. That is intended.
- `{"id!": "5"}` changes from `id != 5` to `id != "5"`, like the equality branch does for strings.
- `cargo test` needs `--no-default-features`, and some Rust tests already failed on `dev`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the tests and see them fail — *why*: it proves the loaded `.so` is the one under test.
2. Edit the four Rust files — *why*: they form one extension, so they are built once.
3. Rebuild, stage the `.so`, and run the Validation Commands.

### `rust/src/bigquery_parser.rs` (MODIFY)
```rust
// occurrences: 1 (verified: rust/src/bigquery_parser.rs:314)
// REPLACE `return Some(format!("{} {} {}", field_expr, first_str, items[1].as_str()));`
        // SECURITY (FEAT-191): the operand is data; IS / IS NOT accept only these keywords.
        if first_str.starts_with("IS") {
            let word = items[1].as_str().to_uppercase();
            if !matches!(word.as_str(), "NULL" | "TRUE" | "FALSE") {
                return None;
            }
            return Some(format!("{} {} {}", field_expr, first_str, word));
        }
        return Some(format!("{} {} {}", field_expr, first_str, dict_operand(&items[1])));

// REPLACE the two date returns (:323 and :325): quote v0 and v1 with bq_quote_string and drop the '...' in the format
                return Some(format!("{} NOT BETWEEN {} AND {}", name, bq_quote_string(&v0), bq_quote_string(&v1)));
                return Some(format!("{} BETWEEN {} AND {}", name, bq_quote_string(&v0), bq_quote_string(&v1)));

// REPLACE `return Some(format!("{} != {}", name, value));` (:369, 1 occurrence)
        return Some(format!("{} != {}", name, bq_quote_string(value)));

// INSERT before `FilterValue::Int(i) => Some(format!("{} = {}", field_expr, i)),` (:216, 1 occurrence)
        FilterValue::Int(_) | FilterValue::Bool(_) | FilterValue::Float(_) if end == "!" => {
            Some(format!("{} != {}", name, value.as_str()))
        }
```
**Why**: `dict_operand` already renders dict operands safely, so lists get the same rule. `name` is the key without its
suffix. FILL IN: check that `name` is as safe as `field_expr` for a dotted JSON key such as `meta.region!`, and use
the resolved base expression if it is not.

### `rust/src/filter_common.rs` (MODIFY)
```rust
// occurrences: 1 (verified: rust/src/filter_common.rs:150)
// INSERT before `FilterValue::Int(i) => Some(format!("{} = {}", key, i)),`
        FilterValue::Int(_) | FilterValue::Bool(_) | FilterValue::Float(_) if end == "!" => {
            Some(format!("{} != {}", name, value.as_str()))
        }
```
**Why**: SQL Server, SOQL and CQL all call this function.

### `rust/src/pgsql_parser.rs` (MODIFY)
```rust
// occurrences: 1 (verified: rust/src/pgsql_parser.rs:466)
// INSERT before `FilterValue::Bool(b) => Some(format!("{} = {}", formatted_key, b)),`
        FilterValue::Bool(b) if end == "!" => Some(format!("{} != {}", name, b)),
```
**Why**: integers and floats already go through `process_str_value`, which handles `!`.

### `rust/src/sql_parser.rs` (MODIFY)
```rust
// occurrences: 1 (verified: rust/src/sql_parser.rs:347)
// REPLACE `where_cond.push(format!("{formatted_key} = {bool_val}"));`
            if end == "!" {
                where_cond.push(format!("{name} != {bool_val}"));
            } else {
                where_cond.push(format!("{formatted_key} = {bool_val}"));
            }

// FILL IN: the fallback branch (`// Fallback: extract as string and quote`, :366) renders `id!='1.5'` for floats.
//          Render `{name} != ` explicitly when `end == "!"` — bounded by AC4.
// FILL IN: in find_keyword_at_depth replace `let mut in_string = false;` (:127, 1 occurrence) with the open quote
//          character (Option<u8>). Inside '...' keep the '' escape. Inside "..." skip a backslash together with the
//          next byte. A quote of the other kind inside a literal is plain text — bounded by AC5.
```
**Why**: BigQuery string literals use double quotes, so their text must not be searched for clauses.

### `tests/test_filter_value_injection.py` (CREATE)
```python
"""FEAT-191: filter values reach SQL only as data (compiled Rust builders)."""
from __future__ import annotations

import pytest

from querysource.parsers import bigquery, sql

SQL = "SELECT * FROM t {where_cond}"
HOSTILE = "0 OR 1=1 --"
pytestmark = pytest.mark.skipif(not (bigquery.HAS_RUST and sql.HAS_RUST), reason="Rust extension not available")


@pytest.mark.parametrize("operator", ["<", ">", ">=", "<=", "<>", "!="])
def test_bigquery_list_operand_is_quoted(operator: str) -> None:
    """The operand of an operator list is a string literal."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"id": [operator, HOSTILE]}, {})
    assert out.endswith(f'WHERE id {operator} "{HOSTILE}"')

# FILL IN: the remaining rows of the Test Specification
```
**Why**: exact SQL is compared, because a substring check would accept a partly quoted value.

### FILL IN checklist
- [ ] `bigquery_parser.rs` — negated dotted JSON keys; bounded by AC4
- [ ] `sql_parser.rs` fallback — negated floats; bounded by AC4
- [ ] `find_keyword_at_depth` — quote tracking; bounded by AC5
- [ ] tests — the rows below

---

## Acceptance Criteria

- [ ] AC1 to AC4 of the spec hold for the Rust builders
- [ ] AC5 holds for the Rust clause search
- [ ] `ruff check` passes on the Python files of this task

---

## Validation Commands

- `pytest tests/test_filter_value_injection.py -q`
- `pytest tests/test_rust_builder_filter_fixes.py -q`
- `pytest tests/test_bigquery_key_hardening.py -q`
- `pytest tests/test_dialect_filter_parity.py -q`
- `pytest tests/unit/test_builder_between_strict.py -q`
- `pytest tests/test_mssql_partial_matching.py -q`

---

## Test Specification

- `IS` / `IS NOT` with a hostile operand: no condition is rendered. With `null`, `NULL`, `true`: rendered.
- `{"id!": HOSTILE}` and `{"id!": "!" + HOSTILE}` on BigQuery: the whole value is one literal.
- A date list with `x' OR 1=1 --`, with and without `!`: both bounds are literals.
- An operand with `"` and `\`: it cannot close the literal.
- `{"id!": 5}`, `{"id!": 1.5}`, `{"id!": True}` in all six builders: `id! =` and `id!=` never appear.
- `order_by` with `a="x ORDER BY y"`, `a="it's ORDER BY"`, `a='say "ORDER BY'` and a real outer `ORDER BY`.
- Unchanged: `{"id": ["<", 5]}` renders `id < 5`; `{"id": ["a", "b"]}` renders `IN`.

---

## Agent Instructions

1. Work in the feature worktree and read the spec first.
2. Re-check every anchor with `grep -c` before editing.
3. Implement the blueprint and complete every `FILL IN`.
4. Run the Validation Commands against rebuilt extensions.
5. Commit only the files listed above, then close with `parrot sdd task close TASK-1020 parsers-abstract-fixes verified`.

---

## Completion Note

*(Agent fills this in when done)*

**BLOCKED 2026-12-29 (execution 3b63277c-cce1-4ca3-9057-48467e46a3bc)** — stale base, host action needed.
Both attempts failed one check, `tests/test_mssql_partial_matching.py::test_mssql_other_dicts_unchanged`
(1 failed, 243 passed on attempt 2). The branch predates FEAT-188 (`cb09748c`), but the compiled
`sqlserver` extension copied into the worktree was built from FEAT-188 source; `dev` removed that test.
Fix: on the host run `parrot sdd worktree sync-base FEAT-191`, rebuild Cython and Rust, then restart the worker.
Held attempts, unresolved and preserved: `ac1bdb75065e43aaaa909c21ad3252d5`,
`484b0ea3ab5d4e99b7be682ab294be1f` (the later one, with more tests).

**STILL BLOCKED 2026-12-30** — the base was not synced (`HEAD` lacks FEAT-188). Both recovery reports were read
(their excerpts are truncated); no decision is recorded and both holds remain. Resume them with execution
`3b63277c-cce1-4ca3-9057-48467e46a3bc`; a new execution id gets `recovery_scope_mismatch`. TASK-1021 to TASK-1023
could not be dispatched either: `coder_plan` keeps TASK-1020 in the first chunk and refuses other task ids
(`task_not_in_plan`).

**Completed by**:
**Date**:
**Notes**:

**Deviations from spec**:
