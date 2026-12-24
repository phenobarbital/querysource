# TASK-963: Protected table guard and guarded SQL

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements the core of spec §3 Module 4. `public.datasources` can be written with the read-write credentials without going through
the API. This task creates the two checks that later tasks call, and wires the first caller, `guard_statements`, which covers
`ExecuteSQL` and the source hooks at once.

---

## Scope

- Create `querysource/interfaces/protected_tables.py`.
- Call `ensure_sql_writable` for each script in `guard_statements` and convert its error to `GuardedSQLError(category="data")`.
- Create `tests/test_protected_tables.py` and add `test_guard_statements_protected` to `tests/test_guarded_sql.py`.

**NOT in scope**: providers, executors and the slug test endpoint (TASK-965); destinations (TASK-966); variables (TASK-967); the Rust `sql_guard`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/interfaces/protected_tables.py` | CREATE | Protected table list and both checks |
| `querysource/interfaces/guarded_sql.py` | MODIFY | Check every script |
| `tests/test_protected_tables.py` | CREATE | Unit tests for both checks |
| `tests/test_guarded_sql.py` | MODIFY | Guard rejection test |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.exceptions import QueryException                 # exceptions.py:6
from querysource.interfaces.guarded_sql import GuardedSQLError, guard_statements   # guarded_sql.py:28,37
```

### Existing Signatures to Use
```python
# querysource/exceptions.py:6
class QueryException(Exception):
    default_code: int = 500
    def __init__(self, message: str, code: int | None = None, **kwargs): ...   # code or default_code
# querysource/interfaces/guarded_sql.py
class GuardedSQLError(QueryException):                       # line 28; __init__(message, *, category); "data" -> 422
def guard_statements(sql: Union[str, List[str]]) -> List[str]:   # line 37; per-script loop at lines 61-65
# tests/test_guarded_sql.py:12
needs_rust = pytest.mark.skipif(not guarded_sql.HAS_RUST, ...)
```

### Does NOT Exist
- ~~table-level checks in `sql_guard`~~: the Rust guard classifies statement kinds, not target tables
- ~~a SQL parser dependency~~: the check is a text match; do not add `sqlglot` or similar
- ~~a setting for the protected list~~: it is a constant by design

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/interfaces/protected_tables.py",
      "action": "CREATE"
    },
    {
      "path": "querysource/interfaces/guarded_sql.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_protected_tables.py",
      "action": "CREATE"
    },
    {
      "path": "tests/test_guarded_sql.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/exceptions.py#QueryException",
    "sym:querysource/interfaces/guarded_sql.py#GuardedSQLError",
    "sym:querysource/interfaces/guarded_sql.py#guard_statements"
  ]
}
```

---

## Implementation Notes

- The regexes below were run against the spec's cases while planning: all writes rejected, all listed reads allowed.
- Import only the stdlib and `querysource.exceptions`: `querysource.providers` imports this package, so anything more risks a cycle.
- Never log the SQL text; it may contain credentials.
- `Table` interpolates names into DDL, so `schema="navigator", table="public.datasources"` reaches the table when `navigator` is the
  database name. That is why the check splits the joined name and compares its last two parts.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Create the module. *Why*: three other tasks import it.
2. Wire `guard_statements` before the Rust guard. *Why*: the protected-table reason is then the one reported, and logged.
3. Write the tests.

### `querysource/interfaces/protected_tables.py` (CREATE)
```python
"""Tables that only their own API may write to (FEAT-185).

The SQL check is a conservative text match, not a parser: it can reject a harmless statement, and it
cannot see writes hidden in database functions, views or dynamic SQL.
"""
from __future__ import annotations

import logging
import re

from querysource.exceptions import QueryException

logger = logging.getLogger(__name__)

PROTECTED_TABLES: frozenset[tuple[str, str]] = frozenset({("public", "datasources")})

_WRITE_RE = re.compile(
    r"\b(?:insert|update|delete|merge|into|truncate|alter|drop|copy|create|grant|revoke|do|call|execute)\b",
    re.IGNORECASE,
)
_NAMES = "|".join(sorted(re.escape(table) for _, table in PROTECTED_TABLES))
# U&"..." identifiers can spell a name with escapes, so they are treated as a possible match.
_TARGET_RE = re.compile(rf'\b(?:{_NAMES})\b|\bu&"', re.IGNORECASE)
_UNSAFE_NAME_RE = re.compile(r'"|;|--|/\*')


class ProtectedTableError(QueryException):
    """Write to a protected table rejected."""

    default_code = 403


def _reject(source: str, table: str) -> None:
    """Log the rejection and raise; never include the SQL text."""
    logger.warning("Protected table write rejected: source=%r table=%r", source, table)
    raise ProtectedTableError(f"{source}: writing to protected table {table!r} is not allowed.")


def ensure_table_writable(schema: str | None, table: str, *, source: str) -> None:
    """Reject a structured write target. Logs a WARNING and raises ProtectedTableError.

    Args:
        schema: Target schema; empty means ``public``.
        table: Target table; may itself be qualified.
        source: Component name used in the log and the message.
    """
    # FILL IN: join "schema.table" (schema or "public"), split on ".", then trim, strip double quotes
    #   and lowercase each part. _reject when a part still matches _UNSAFE_NAME_RE, or when the last two
    #   parts are in PROTECTED_TABLES - bounded by spec §3 M4 "Table rule" and the note above.


def ensure_sql_writable(sql: object, *, source: str) -> None:
    """Reject SQL that may write to a protected table; non-str values are ignored.

    Logs a WARNING and raises ProtectedTableError.
    """
    if isinstance(sql, str) and _WRITE_RE.search(sql) and _TARGET_RE.search(sql):
        _reject(source, "public.datasources")
```
**Why this shape**: one `_reject` keeps the log and the message identical for every caller. Code 403 comes from `default_code`, which
`QueryException` uses when no code is given.

### `querysource/interfaces/guarded_sql.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from querysource.exceptions import QueryException' <file>)
# AFTER — insert below `from querysource.exceptions import QueryException` (verified: guarded_sql.py:15)
from querysource.interfaces.protected_tables import ProtectedTableError, ensure_sql_writable

# occurrences: 1 (verified: grep -cF 'statements.extend(sql_guard(script))' <file>)
# REPLACE the loop body at guarded_sql.py:62-65 with:
        try:
            ensure_sql_writable(script, source="guarded_sql")
            statements.extend(sql_guard(script))
        except (ProtectedTableError, ValueError) as err:
            raise GuardedSQLError(f"script {index}: {err}", category="data") from err
```
**Why**: `ExecuteSQL` and the hooks already translate `GuardedSQLError`, so they need no change.

### `tests/test_guarded_sql.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_guard_statements_no_rust_fails_closed(monkeypatch) -> None:' <file>)
# BEFORE — insert above that function (verified: test_guarded_sql.py:60)
@needs_rust
def test_guard_statements_protected() -> None:
    """FEAT-185: scripts that write to public.datasources never reach the database."""
    with pytest.raises(GuardedSQLError) as exc:
        guard_statements(["DELETE FROM t", "INSERT INTO public.datasources (name) VALUES ('x')"])
    assert exc.value.category == "data"
    assert "script 2" in str(exc.value)
```
**Why**: it proves that every script in a list is checked, not only the first.

### FILL IN checklist
- [ ] `ensure_table_writable`: normalization and comparison; bounded by spec §3 M4 "Table rule"
- [ ] `tests/test_protected_tables.py`: test bodies; bounded by spec §4 `test_sql_rejects_writes`, `test_sql_allows`

---

## Acceptance Criteria

- [ ] Every write form in the test list is rejected with code 403; plain reads and writes to other tables pass
- [ ] Quoted, mixed-case, unqualified and database-qualified table names are rejected
- [ ] One WARNING per rejection, without the SQL text
- [ ] `guard_statements` raises `GuardedSQLError` with category `data`
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/test_protected_tables.py -q`
- `pytest tests/test_guarded_sql.py -q`
- `pytest tests/test_source_hooks.py -q`
- `pytest tests/test_destination_execute_sql.py -q`

---

## Test Specification

```python
# tests/test_protected_tables.py
import logging

import pytest

from querysource.interfaces.protected_tables import (
    ProtectedTableError,
    ensure_sql_writable,
    ensure_table_writable,
)

REJECTED = [
    "INSERT INTO public.datasources(name) VALUES (1)",
    'UPDATE "public"."datasources" SET a=1',
    "DELETE FROM Public.DataSources",
    "WITH x AS (DELETE FROM datasources RETURNING *) SELECT * FROM x",
    "SELECT 1 INTO datasources",
    "TRUNCATE datasources",
    "ALTER TABLE datasources ADD x int",
    "CREATE VIEW v AS SELECT * FROM datasources",
    "insert/**/into/**/public./**/datasources values(1)",
    'INSERT INTO U&"d\\0061tasources" VALUES (1)',
]
ALLOWED = [
    "SELECT * FROM public.datasources",
    "SELECT updated_at, created_at FROM datasources",
    "INSERT INTO my_datasources VALUES (1)",
    "UPDATE troc.stores SET a = 1",
    {"collection": "datasources", "insert": 1},
    None,
]


@pytest.mark.parametrize("sql", REJECTED)
def test_sql_rejects_writes(sql, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(ProtectedTableError) as exc:
        ensure_sql_writable(sql, source="t")
    assert exc.value.code == 403
    # FILL IN: exactly one "Protected table write rejected" record, and it does not contain the SQL


@pytest.mark.parametrize("sql", ALLOWED)
def test_sql_allows(sql):
    ensure_sql_writable(sql, source="t")


# FILL IN: test_table_rejects for (None, "datasources"), ("", "DataSources"), ('"public"', '"datasources"'),
#   ("navigator", "public.datasources"), ("navigator.public", "datasources"), ("public", "x; drop"), ("public", 'a"b')
# FILL IN: test_table_allows for ("troc", "datasources"), ("public", "stores")
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-963 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 252.3s · Tokens: 57231. No review corrections. Merge-tier validation green.

**Deviations from spec**: none
