# TASK-1013: Fail closed for unmapped drivers and fix the guard's edge cases

**Feature**: FEAT-193 — Fail-closed read-only guard for ad-hoc SQL
**Spec**: `sdd/specs/queries-readonly-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:e7ff57a0e1a0`
**Discovered-from**: `issue:430e292da766`

---

## Context

Implements the whole spec. The guard is the only barrier in front of ad-hoc SQL on `queries/run`.

---

## Scope

- Add `QS_READONLY_ANSI_DRIVERS` to `querysource/conf.py`: lower-cased names, empty by default.
- Refuse a driver that is not unchecked, not mapped and not in that set.
- Refuse MySQL executable comments for an operator-accepted driver as well.
- Fix the four edge cases of the spec (AC3 to AC6).
- Map `cockroachdb` to `postgres`.
- Update the existing tests that pass unmapped drivers, and add the new ones.

**NOT in scope**: changing `Executor`, the statement tables or the T-SQL word list.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/readonly.py` | MODIFY | Guard changes |
| `querysource/conf.py` | MODIFY | New setting |
| `tests/test_queries_readonly.py` | MODIFY | New and updated tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.queries.readonly import UNCHECKED_DRIVERS, ensure_read_only  # verified: tests/test_queries_readonly.py
from querysource.exceptions import ParserError, QueryNotAllowed  # verified: querysource/queries/readonly.py:11
```

### Existing Signatures to Use
```python
# querysource/queries/readonly.py
def ensure_read_only(query: str | dict | None, driver: str) -> None:  # line 56
def _parse(text: str, dialect: str | None) -> list[exp.Expression]:  # line 87
def _check_tsql_words(query: str) -> None:  # line 101
def _check_explain(text: str, dialect: str | None) -> None:  # line 139
def _not_allowed(kind: str) -> QueryNotAllowed:  # line 156
```

### Does NOT Exist
- ~~`conf.QS_READONLY_ANSI_DRIVERS`~~ — you create it.
- ~~a `dialect` argument on `ensure_read_only`~~ — the signature does not change.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/queries/readonly.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/conf.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_queries_readonly.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/queries/readonly.py#ensure_read_only",
    "sym:querysource/queries/readonly.py#_parse",
    "sym:querysource/queries/readonly.py#_check_tsql_words",
    "sym:querysource/queries/readonly.py#_check_explain"
  ]
}
```

---

## Implementation Notes

- sqlglot 30.30.0 is installed. Checked on it: the MySQL comment above parses as `Select` with the default dialect, and the current CQL pattern takes 0.11 s, 0.44 s and 1.8 s for 5,000, 10,000 and 20,000 spaces.
- Check what `READONLY_DIALECTS` gives for the driver names in `querysource/datasources/drivers/__init__.py::SUPPORTED` and list in the Completion Note every SQL driver that is now refused.

---

## Implementation Blueprint

### Steps (in order)
1. Add the setting — *why*: the operator, not the guard, knows that a database user is read-only.
2. Add the refusal right after the string check — *why*: nothing may be parsed with a guessed dialect.
3. Fix the edge cases, each with its test.
4. Update `test_rejects_nested_comments`: for `jdbc`, `odbc`, `sa` and `snowflake` patch the setting so the nested-comment check is what refuses.

### `querysource/conf.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'MEMCACHE_DRIVER = config.get(' querysource/conf.py)
# insert below `MEMCACHE_DRIVER = config.get(` (verified: querysource/conf.py:119)
# (place it near the other QS_* settings instead if there is a block for queries/run)
# SQL drivers without a known dialect that queries/run accepts anyway. List one only when its
# database user is read-only: the guard cannot prove that its statements only read.
QS_READONLY_ANSI_DRIVERS = frozenset(
    name.strip().lower() for name in config.getlist("QS_READONLY_ANSI_DRIVERS", fallback=[]) if name.strip()
)
```
**Why**: AC1 and AC2. The default is empty, so the guard fails closed.

### `querysource/queries/readonly.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    dialect = READONLY_DIALECTS.get(driver)' querysource/queries/readonly.py)
# replace `    dialect = READONLY_DIALECTS.get(driver)` (verified: querysource/queries/readonly.py:74)
    dialect = READONLY_DIALECTS.get(driver)
    if dialect is None and driver not in _CQL_DRIVERS and driver.lower() not in conf.QS_READONLY_ANSI_DRIVERS:
        raise QueryNotAllowed("QS: read-only checks are not available for this driver")
    if dialect in (None, "mysql") and driver not in _CQL_DRIVERS and _MYSQL_EXECUTABLE_COMMENT.search(query):
        raise QueryNotAllowed("QS: executable comments are not allowed")
# import the module (`from .. import conf`) so tests can patch the setting

# _CQL_ALLOW_FILTERING: anchor on a non-space and strip first, so whitespace is never rescanned
# FILL IN: linear check — bounded by AC5 (e.g. rstrip the text and its final ";", then compare the last two
#          words with a bounded suffix; do not use a pattern that starts with an unanchored \s+)

# _parse and _check_tsql_words: any exception type from sqlglot becomes ParserError
# FILL IN: catch Exception around the sqlglot calls only, never around _not_allowed — bounded by AC6

# _check_explain: "(SELECT 1)" is the statement, not an option list
# FILL IN: treat the parentheses as the statement when `rest` is empty — bounded by AC4
```
**Why**: The refusal comes before any parsing. Broad `except` is correct here only because it turns into a refusal.

### FILL IN checklist
- [ ] Linear CQL check — AC5
- [ ] Exception mapping in `_parse` and `_check_tsql_words` — AC6
- [ ] `EXPLAIN (SELECT 1)` — AC4
- [ ] `memcache` in `UNCHECKED_DRIVERS` — AC3

---

## Acceptance Criteria

- [ ] AC1 to AC7 of the spec hold.
- [ ] Each new test fails when its fix is reverted.

---

## Validation Commands

- `pytest tests/test_queries_readonly.py -q`
- `pytest tests/handlers/test_queryexecutor_readonly.py -q`

---

## Test Specification

```python
@pytest.mark.parametrize("driver", ["jdbc", "odbc", "sa", "made_up"])
def test_unmapped_driver_is_refused(driver: str) -> None:
    with pytest.raises(QueryNotAllowed):
        ensure_read_only("SELECT 1", driver)


def test_operator_can_accept_a_driver(monkeypatch) -> None:
    """A listed driver is parsed; an executable comment is still refused."""


def test_unexpected_parser_error_is_a_parser_error(monkeypatch) -> None:
    """sqlglot.parse raising KeyError answers ParserError."""
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug queries-readonly-fixes --feature-id FEAT-193`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1013 queries-readonly-fixes verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1013
- Feature: queries-readonly-fixes
- Implementation SHA: 2bfd9fdcf5fd10353539b3282057ebae39168635
- Closed at (UTC): 2026-12-29T22:24:14+00:00
- Fix commits: 2bfd9fdcf5fd10353539b3282057ebae39168635

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| ac4_note | EXPLAIN (DELETE FROM t) is refused as ParserError (400) because sqlglot cannot parse it |
| close | Nothing omitted from the blueprint. Format pass not performed (black missing). Residual risk: previously accepted unmapped drivers now get 403 |
| refused_sql_drivers | Of datasources SUPPORTED, only jdbc is now refused. odbc, sa, snowflake and unknown names are refused too, until listed in QS_READONLY_ANSI_DRIVERS |
| reuse_assessment | R6: single change to ensure_read_only; config.getlist and str.rsplit reused; Executor._guard_query unchanged |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 191s (host notification) · Tokens: 104486 total |
