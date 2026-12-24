# TASK-970: Read-only SQL guard with sqlglot

**Feature**: FEAT-186 — Read-only guard for queries/run and debug log for raw queries
**Spec**: `sdd/specs/log-queries-run.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1: the function that decides whether a query only reads. The rules below were run against 77 queries when this
task was written, with the expected result in every case.

---

## Scope

- Add `QueryNotAllowed` (403) to `querysource/exceptions.py`.
- Create `ensure_read_only` in `querysource/queries/readonly.py`.
- Write the unit tests with the full corpus of spec §4.

**NOT in scope**: calling the guard (TASK-971); `pyproject.toml` (TASK-972); non-SQL drivers; changes to `querysource/semantic/`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/readonly.py` | CREATE | `ensure_read_only` |
| `querysource/exceptions.py` | MODIFY | `QueryNotAllowed` |
| `tests/test_queries_readonly.py` | CREATE | Corpus tests |
| `tests/test_exception_codes.py` | MODIFY | Default code of the new exception |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.exceptions import ParserError, QueryException              # exceptions.py:109 (default_code 400), :6
from querysource.semantic.dialects import DRIVER_DIALECTS, NON_SQL_DRIVERS  # dialects.py:6,16; does not import sidemantic
import sqlglot                                                              # 30.30.0 in .venv
from sqlglot import exp
from sqlglot.errors import SqlglotError                                     # base of ParseError and TokenError
```

### Existing Signatures to Use
```python
# querysource/exceptions.py
class QueryException(Exception):                                            # line 6
    default_code: int = 500
    def __init__(self, message: str, code: int | None = None, **kwargs): ...

# DRIVER_DIALECTS keys: pg, pg_admin, bigquery, mysql, mariadb (→ mysql), sqlserver (→ tsql), oracle, sqlite
```

### Does NOT Exist
- `exp.Explain`: `EXPLAIN` is `exp.Command`, or `exp.Describe` in MySQL (`EXPLAIN ANALYZE` has `style="ANALYZE"`).
- An `"ansi"` or Cassandra dialect in sqlglot: use `None`. Do not call `dialect_for_driver`, which returns `"ansi"`.
- `exp.Select` as a subclass of `exp.DDL` or `exp.DML`: it is an `exp.Query`.
- `.errors` on every sqlglot exception: `ParseError` has it, `TokenError` may not.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/queries/readonly.py",
      "action": "CREATE"
    },
    {
      "path": "querysource/exceptions.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_queries_readonly.py",
      "action": "CREATE"
    },
    {
      "path": "tests/test_exception_codes.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/exceptions.py#QueryException",
    "sym:querysource/exceptions.py#ParserError"
  ]
}
```

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add the exception. *Why*: `QueryExecutor` turns `code` into the HTTP status, so 403 needs no handler change.
2. Write part 1 and part 2 of `readonly.py` in the same file.
3. Complete `_check_statement` and `_check_explain`.
4. Write the tests.

### `querysource/exceptions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class RawQueryPlaceholderError(ParserError):' <file>)
# BEFORE — insert above `class RawQueryPlaceholderError(ParserError):` (verified: exceptions.py:113)
class QueryNotAllowed(QueryException):
    """The statement is not permitted on this endpoint (HTTP 403)."""

    default_code = 403


```

### `querysource/queries/readonly.py` (CREATE) — part 1
```python
"""Read-only guard for ad-hoc SQL (FEAT-186)."""
from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from ..exceptions import ParserError, QueryNotAllowed
from ..semantic.dialects import DRIVER_DIALECTS, NON_SQL_DRIVERS

# sqlglot logs the SQL text at WARNING whenever it falls back to a Command node.
logging.getLogger("sqlglot").setLevel(logging.ERROR)

READONLY_DIALECTS: dict[str, str] = {
    **DRIVER_DIALECTS,
    "postgres": "postgres",
    "clickhouse": "clickhouse",
    "aioch": "clickhouse",
    "athena": "athena",
}
_CQL_DRIVERS: frozenset[str] = frozenset({"cassandra", "scylladb"})
UNCHECKED_DRIVERS: frozenset[str] = (NON_SQL_DRIVERS - _CQL_DRIVERS) | {
    "couchbase",
    "couchdb",
    "dynamodb",
    "memcached",
}
_WRITE_NODES = (exp.DDL, exp.DML, exp.Drop, exp.Alter, exp.TruncateTable, exp.Into, exp.Command)
_MYSQL_EXECUTABLE_COMMENT = re.compile(r"/\*M?!")
_CQL_ALLOW_FILTERING = re.compile(r"\s+ALLOW\s+FILTERING\s*;?\s*$", re.IGNORECASE)
_ANALYZE = re.compile(r"\bANALYZE\b", re.IGNORECASE)
_EXPLAIN_PREFIX = re.compile(
    r"\s*(?:\((?P<options>[^()]*)\)|VERBOSE\b|QUERY\s+PLAN\b)?(?P<rest>.*)",
    re.IGNORECASE | re.DOTALL,
)


def ensure_read_only(query: str | dict | None, driver: str) -> None:
    """Return None when every statement in ``query`` only reads.

    Drivers in ``UNCHECKED_DRIVERS`` are not checked. Drivers without a mapped
    dialect use sqlglot's default one.

    Args:
        query: The text exactly as it will be sent to the database.
        driver: The driver that will run it.

    Raises:
        QueryNotAllowed: A statement is not read-only (403).
        ParserError: Unparseable, empty or non-string SQL (400).
    """
    if driver in UNCHECKED_DRIVERS:
        return
    if not isinstance(query, str):
        raise ParserError("QS: the query must be a SQL string")
    dialect = READONLY_DIALECTS.get(driver)
    if dialect == "mysql" and _MYSQL_EXECUTABLE_COMMENT.search(query):
        raise QueryNotAllowed("QS: executable comments are not allowed")
    text = _CQL_ALLOW_FILTERING.sub("", query) if driver in _CQL_DRIVERS else query
    for statement in _parse(text, dialect):
        _check_statement(statement, dialect)
```
**Why this shape**: the caller's text is never modified; `text` exists only for the check, because sqlglot rejects `ALLOW FILTERING`. MySQL
and MariaDB execute `/*! … */` comments and sqlglot drops them, so they are rejected from the raw text.

### `querysource/queries/readonly.py` (CREATE) — part 2, same file
```python
def _parse(text: str, dialect: str | None) -> list[exp.Expression]:
    """Parse ``text``; raise ParserError when it is invalid or has no statement."""
    try:
        parsed = sqlglot.parse(text, read=dialect)
    except (SqlglotError, ValueError, RecursionError) as ex:
        errors = getattr(ex, "errors", None)
        where = " (line {line}, col {col})".format(**errors[0]) if errors else ""
        raise ParserError(f"QS: cannot parse the query{where}") from ex
    statements = [node for node in parsed if node is not None and not isinstance(node, exp.Semicolon)]
    if not statements:
        raise ParserError("QS: the query is empty")
    return statements


def _check_statement(statement: exp.Expression, dialect: str | None) -> None:
    """Raise QueryNotAllowed unless ``statement`` is in the spec's allowed table."""
    # FILL IN: the decision — bounded by spec §2 "Allowed statements", in this order:
    #   1. exp.Command: statement.name.upper() == "SHOW" passes; "EXPLAIN" goes to
    #      _check_explain(statement.text("expression"), dialect); any other name is rejected. Return here.
    #   2. Anything that is not exp.Query, exp.Show or exp.Describe is rejected.
    #   3. exp.Describe whose args.get("style") contains ANALYZE is rejected.
    #   4. Any node of statement.walk() that is one of _WRITE_NODES is rejected.


def _check_explain(text: str, dialect: str | None) -> None:
    """Check the text after EXPLAIN: no ANALYZE, and only queries inside."""
    match = _EXPLAIN_PREFIX.match(text)
    # FILL IN: reject when text starts with ANALYZE or match["options"] contains it (_ANALYZE). Then
    #   _parse(match["rest"], dialect); every inner statement must be exp.Query and pass _check_statement.
    #   — bounded by spec §2 "Allowed statements"


def _not_allowed(kind: str) -> QueryNotAllowed:
    """Build the 403 error for a statement type."""
    return QueryNotAllowed(f"QS: {kind} is not allowed; only read-only statements can run here")
```
**Why this shape**: never put `str(ex)` in the message: sqlglot adds terminal color codes and the SQL. Use `node.key.upper()` as `kind`,
for example `DROP`.

### `tests/test_exception_codes.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '(exc.DataNotFound, 404),' <file>)
# AFTER — insert below that line (verified: test_exception_codes.py:21)
    (exc.QueryNotAllowed, 403),
```

### FILL IN checklist
- [ ] `_check_statement`: the four rules; bounded by spec §2
- [ ] `_check_explain`: ANALYZE and inner statements; bounded by spec §2
- [ ] `tests/test_queries_readonly.py`: full corpus; bounded by spec §4

---

## Acceptance Criteria

- [ ] Every query in the accepted corpus of spec §4 returns `None`.
- [ ] Every query in the rejected corpus raises `QueryNotAllowed` with code 403.
- [ ] Empty, comment-only, broken, unterminated and 3000-level nested SQL, and a dict on `pg`, raise `ParserError` with code 400.
- [ ] `/*!` and `/*M!` comments are rejected on `mysql` and `mariadb`.
- [ ] CQL `SELECT … ALLOW FILTERING` passes and `DROP KEYSPACE k` is rejected.
- [ ] Error messages contain no escape codes and no SQL text.
- [ ] `import querysource.queries.readonly` does not import `sidemantic`.
- [ ] `ruff check` reports no new findings in the changed files.

---

## Validation Commands

- `pytest tests/test_queries_readonly.py -q`
- `pytest tests/test_exception_codes.py -q`

---

## Test Specification

```python
# tests/test_queries_readonly.py
import pytest

from querysource.exceptions import ParserError, QueryNotAllowed
from querysource.queries.readonly import ensure_read_only

ALLOWED = [
    ("pg", "SELECT 1; -- end"),
    ("pg", "EXPLAIN (FORMAT JSON) SELECT 1"),
    ("pg", "SELECT 'DROP TABLE t'"),
    ("mysql", "SHOW TABLES"),
    ("sqlserver", "SELECT TOP 5 * FROM [a].[b] WITH (NOLOCK)"),
    ("cassandra", "SELECT * FROM t WHERE a = 1 ALLOW FILTERING"),
    # FILL IN: the rest of the accepted corpus — bounded by spec §4
]
REJECTED = [
    ("pg", "drop/**/table t"),
    ("pg", "ALTER SYSTEM SET x = 1"),
    ("pg", "SELECT 1; DROP TABLE t"),
    ("pg", "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d"),
    ("pg", "EXPLAIN (ANALYZE, BUFFERS) DELETE FROM t"),
    ("mariadb", "/*M!100100 DROP TABLE t */"),
    ("sqlserver", "EXEC('DROP TABLE t')"),
    # FILL IN: the rest of the rejected corpus — bounded by spec §4
]


@pytest.mark.parametrize("driver,query", ALLOWED)
def test_allows_reads(driver, query):
    assert ensure_read_only(query, driver) is None


@pytest.mark.parametrize("driver,query", REJECTED)
def test_rejects_non_reads(driver, query):
    with pytest.raises(QueryNotAllowed) as err:
        ensure_read_only(query, driver)
    assert err.value.code == 403


@pytest.mark.parametrize("query", ["", "-- c", "SELECT FROM WHERE (", "SELECT 'abc", {"a": 1}, None])
def test_rejects_unparseable(query):
    with pytest.raises(ParserError) as err:
        ensure_read_only(query, "pg")
    assert err.value.code == 400
    assert "\x1b" not in str(err.value)
    # FILL IN: add "SELECT " + "(" * 3000 + "1" + ")" * 3000 to the parameters


def test_unchecked_drivers():
    assert ensure_read_only({"collection": "x"}, "mongo") is None
    assert ensure_read_only("r.table('x')", "rethink") is None
```

---

## Agent Instructions

1. **Work in the feature worktree**: `parrot sdd worktree ensure --slug log-queries-run --feature-id FEAT-186`.
2. **Read the spec** (`sdd/specs/log-queries-run.spec.md`) and check that every `Depends-on` task is `"done"` in `sdd/tasks/index/log-queries-run.json`.
3. **Verify the Codebase Contract** before writing code. FEAT-185 (TASK-962, TASK-965) edits some of the same files, so line
   numbers may have moved: attach to the anchor text, not to the number.
4. **Update the index** to `"in-progress"` with `started_at`, and commit only that file.
5. **Implement** from the blueprint, complete every `FILL IN`, and run the Validation Commands and `ruff check`.
6. **Commit the code**, staging only the files listed in this task.
7. **Close** with `parrot sdd task close TASK-970 log-queries-run verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-coder seats gpt-5.6-terra (attempts 1-2) and gpt-5.6-luna (attempt 3, merged), reviewed by sdd-worker
**Date**: 2026-12-24
**Notes**: Review fixes in 0476fb98. 70 tests passed after them.
All three engine task gates failed at import: attempt sub-worktrees have no compiled extensions. After building them
the engine reported the gate as unavailable ("attempt has no execution_id"), so the branch was merged with git
(ee851b94) and validated with the merge-tier check.

**Deviations from spec**: two checks beyond spec §2/§3: `ANALYSE` is rejected like `ANALYZE`, and a `/*` inside a
block comment is rejected (403) on every dialect except PostgreSQL and T-SQL.

**Added after the feature code review** (159b046f, 58f9429c): on T-SQL, statement words outside literals, quoted
names and comments are rejected (statements need no `;`); `mssql` and `mysqlclient` map to their dialects;
`EXPLAIN` options containing `&` are rejected. Feature-tier validation: 156 passed. Residual risk: issue:e7ff57a0e1a0.
