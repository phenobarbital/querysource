# TASK-1015: SQL Server comparison filters and default field list

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:7f4b442c0887`

---

## Context

Part 2 of `issue:7f4b442c0887`. Part 1 (`driver:use`) is tracked in `issue:c176a67a818d`, blocked by FEAT-192. An OData or qsurl read of a SQL Server slug with `price gt 1` fails, and one
without `$select` renders an empty column list. Reproduced on `dev` at 5cb3a699 with
`msSQLParser.build_query()`, on the Rust and the Cython paths alike:

| `query_raw` | filter | fields | limit | today |
|---|---|---|---|---|
| `SELECT * FROM t {filter}` | `{"price": {">": 1}}` | `[]` | — | `ValueError: Space not allowed in string format specifier` |
| `SELECT * FROM t {filter}` | `{"price": {">=": 1, "<": 5}}` | `[]` | — | `ValueError: Invalid format specifier` |
| `SELECT * FROM t {filter}` | `{}` | `[]` | — | `SELECT   FROM t ` |
| `SELECT {fields} FROM t {filter}` | `{}` | `[]` | 10 | `SELECT  TOP 10  FROM t ` |
| `SELECT * FROM t {filter}` | `{}` | `["a"]` | 10 | `TOP` is lost (`{limit}` is never filled) |

Causes: the comparison dict falls through to the generic branch and is stringified, braces included, into the
SQL template; `process_fields` has no branch for an empty list; `limiting` fills `{fields}`, not `{limit}`.

## Scope

- Render an all-comparison dict (`is_comparison_dict`) in both twins: `key op literal`, several operators joined
  with ` AND ` inside parentheses, like `sql.pyx`. Rust and Cython output must be identical.
- Make an empty `fields` list and `None` select `*`; make `limiting` fill `{limit}` with `TOP n`.
- Replace the test that pins the broken rendering.

**NOT in scope**: other dict shapes (mixed or unknown operators keep today's branch), adding SORT/LIMIT/OFFSET/RANGE
to `sqlserverProvider.capabilities`, `TOP` for a raw query with its own column list, the generic list/str branches.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/parsers/sqlserver.pyx` | MODIFY | comparison branch, field default, `TOP` |
| `rust/src/mssql_parser.rs` | MODIFY | comparison branch and unit tests |
| `tests/test_mssql_partial_matching.py` | MODIFY | replace `test_mssql_other_dicts_unchanged` |
| `tests/test_mssql_comparison_filters.py` | CREATE | both paths plus `build_query` |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.models import QueryObject                       # used by tests/test_mssql_partial_matching.py
from querysource.parsers import sqlserver as mssqlmod
from querysource.parsers.sqlserver import msSQLParser
```
In `sqlserver.pyx`, `is_comparison_dict`, `base_key` (line 12) and `Entity` (line 11) are already imported.

### Existing Signatures to Use
```python
# querysource/parsers/filter_values.py
def is_comparison_dict(value: dict) -> bool   # non-empty and every key in >=, <=, <>, !=, <, >
# querysource/types/validators.pyx
Entity.quoteString(value)                     # idempotent '...' quoting; T-SQL has no backslash escapes
```
```rust
// rust/src/filter_common.rs
pub enum FilterValue { Str(String), Int(i64), Float(f64), Bool(bool), List(Vec<FilterValue>), Null }
pub fn extract_filter_value(obj: &Bound<'_, PyAny>) -> FilterValue   // a whole float becomes Int
// rust/src/validators.rs
pub fn quote_string(value: &str, no_dblquoting: bool) -> String      // idempotent
// rust/src/mssql_parser.rs
fn is_safe_key(key: &str) -> bool             // must guard the new branch, as it guards the LIKE one
```

### Does NOT Exist
- ~~a comparison helper shared by the Rust parsers~~ — each dialect has its own; do not refactor them.
- ~~`quote_sql_literal` for SQL Server~~ — it doubles backslashes; T-SQL must not.
- ~~`TRUE` / `FALSE` literals in T-SQL~~ — a boolean operand is `1` / `0`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/parsers/sqlserver.pyx", "action": "MODIFY"},
    {"path": "rust/src/mssql_parser.rs", "action": "MODIFY"},
    {"path": "tests/test_mssql_partial_matching.py", "action": "MODIFY"},
    {"path": "tests/test_mssql_comparison_filters.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:rust/src/mssql_parser.rs#mssql_filter_conditions",
    "sym:tests/test_mssql_partial_matching.py#test_mssql_other_dicts_unchanged"
  ]
}
```

## Implementation Notes

- Values reach the builder already pre-quoted by `is_valid`, so the quoting used must be idempotent.
- Rebuild before testing, inside this worktree only: `python setup.py build_ext --inplace`, then build the Rust wheel
  as the `stage-rust` target of `Makefile` does and copy its `.so` into this worktree's `querysource/qs_parsers/`.
  Never `maturin develop`, `make build-rust` or `make clean`: they change or wipe the shared environment.
  If the Rust build is impossible in the sandbox, say so and record the Rust cases as host-deferred.

## Implementation Blueprint

### Steps (in order)
1. Add the Cython operand helper and branch — *why*: it defines the expected text.
2. Mirror it in Rust — *why*: the Rust path runs first in production.
3. Fix `process_fields` and `limiting` together — *why*: with `*` filled in, `TOP` can no longer ride on `{fields}`.
4. Replace the pinned test, add the new file, rebuild, run.

### `querysource/parsers/sqlserver.pyx` (MODIFY)
```cython
# occurrences: 1 (verified: grep -c 'cdef class msSQLParser(SQLParser):')
# BEFORE — insert above `cdef class msSQLParser(SQLParser):`
cdef str mssql_comparison_operand(object value):
    """Render a comparison operand: numbers bare, booleans as 1/0, the rest quoted."""
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, float)):
        return str(value)
    return Entity.quoteString(str(value))
```
```cython
# occurrences: 1 (verified: grep -c '# other dicts keep today')
# BEFORE — insert above `# other dicts keep today's fallthrough (final else branch)`, inside `if isinstance(value, dict):`
                    if is_comparison_dict(value):
                        parts = [f"{key} {op} {mssql_comparison_operand(v)}" for op, v in value.items()]
                        where_cond.append(parts[0] if len(parts) == 1 else '(' + ' AND '.join(parts) + ')')
                        continue
```
```cython
# occurrences: 1 (verified: grep -c "elif self.fields is None:")
# REPLACE the last two branches of process_fields (`elif self.fields is None:` and `elif '{fields}' in ...`) with
        else:
            _sql = _sql.format_map(SafeDict(fields='*'))
```
```cython
# occurrences: 1 (verified: grep -c 'limit = f"TOP {limit} {{fields}}"')
# REPLACE that line and the `format_map` line below it with
            _sql = _sql.format_map(SafeDict(limit=f"TOP {limit}"))
```
**Why**: an empty string for `fields` must also mean `*`; check that the `isinstance(self.fields, str)` branch does
not take `''`. FILL IN: keep the non-finite float case (`nan`, `inf`) from rendering bare — quote it, as Rust must.

### `rust/src/mssql_parser.rs` (MODIFY)
```rust
// AFTER the `if let Some((op, operand)) = check_entries(...)` block, still inside `if let Ok(d) = ...cast::<PyDict>()`
            // Only operators from the allowlist, in dict order (twin of sqlserver.pyx).
            if !pairs.is_empty() && pairs.iter().all(|(op, _)| COMPARISON_TOKENS.contains(&op.as_str())) {
                if is_safe_key(&key) {
                    let parts: Vec<String> = d
                        .iter()
                        .zip(&pairs)
                        .map(|((_, v), (op, _))| format!("{} {} {}", key, op, comparison_operand(&extract_filter_value(&v))))
                        .collect();
                    items.push(MssqlItem::Done(if parts.len() == 1 {
                        parts[0].clone()
                    } else {
                        format!("({})", parts.join(" AND "))
                    }));
                }
                continue;
            }
```
FILL IN: `const COMPARISON_TOKENS` (as in `bigquery_parser.rs:25`) and
`fn comparison_operand(value: &FilterValue) -> String` — bounded by equality with the Cython helper for `int`,
fractional and whole `float`, `bool`, `str` (with `'`, pre-quoted, and the text `true`), and `datetime.date`.
`quote_string` returns `true`/`null` bare: align the twins by test, not by assumption.

### `tests/test_mssql_partial_matching.py` (MODIFY)
Delete `test_mssql_other_dicts_unchanged` (1 occurrence): it asserts the broken text for `{">=": 5}`.

### `tests/test_mssql_comparison_filters.py` (CREATE)
Reuse the `PATHS` / `_make_parser` pattern of `tests/test_mssql_partial_matching.py`. FILL IN: one parametrised corpus
run on both paths, one `build_query` test per row of the Context table, an unsafe key (`"a;b"`) that is dropped.

### FILL IN checklist
- [ ] `comparison_operand` / `mssql_comparison_operand` parity, non-finite floats included
- [ ] `''` as `fields`
- [ ] test corpus

## Acceptance Criteria

- [ ] Every row of the Context table renders valid T-SQL: `price > 1`, `(price >= 1 AND price < 5)`, `*` when no fields are given, `TOP 10` with and without fields.
- [ ] Rust and Cython render the same text for the whole corpus; a quote in a value is doubled, never closes the literal.
- [ ] An unsafe key adds no condition in either path.
- [ ] `ruff check` passes on the test files.

## Validation Commands

- `pytest tests/test_mssql_comparison_filters.py -q`
- `pytest tests/test_mssql_partial_matching.py -q`
- `pytest tests/test_dialect_filter_parity.py -q`
- `pytest tests/test_partial_matching_conformance.py -q`
- `pytest tests/test_cython_builder_filter_fixes.py -q`
- `pytest tests/unit/test_builder_between_strict.py -q`

## Completion Note


- Task: TASK-1015
- Feature: querysource-powerbi
- Implementation SHA: 74970f38ce1662a2a573d574c4b1c4a58b67c5b8
- Closed at (UTC): 2026-12-29T20:28:21+00:00
- Fix commits: 74970f38ce1662a2a573d574c4b1c4a58b67c5b8

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| checks | merge tier 2268 passed, 3 skipped after rebuilding the worktree extensions; cargo test mssql 18 passed; engine lint not performed (black missing) |
| feedback | coder-feedback:03499b40648fc9be296392a5 — True/False strings unquoted on the Rust path; fixed in 74970f38, corpus cases added |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 802s · Tokens: n/a |

Post-feature code review (4aa06014): a slug's trailing {limit} repeated TOP; fixed, with build_query cases. Feedback coder-feedback:daeae20a2666a3464edecd1d. Deferred: issue:feb98ba52bf6, issue:a7a77f0059f4, issue:6b9b2c5e7fc9.
