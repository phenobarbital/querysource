---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, sql-guard, sqlglot, logging, raw-query]
docs:
  policy: none
---

# Feature Specification: Read-only guard and debug log for queries/run

**Feature ID**: FEAT-186
**Date**: 2026-12-24
**Author**: Jesus Lara
**Status**: draft
**Target version**: 5.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

`POST /api/v1/queries/run` sends the caller's text to the database as it arrives. Two things are missing:

1. **No trace of what ran.** Neither `QueryExecutor.query` nor `Executor.query` logs the query.
2. **No statement check.** Any caller who passes PBAC (or any caller, when PBAC is off) can run `DROP`, `ALTER` or
   any other write with the datasource's credentials.

### Goals
- Log at DEBUG every query that `queries/run` executes.
- Use sqlglot to accept only read statements on SQL drivers, and reject everything else before a connection is opened.
- Reject SQL that sqlglot cannot parse.

### Non-Goals (explicitly out of scope)
- `POST /api/v2/test/queries`, inline queries in `/api/v3/queries`, and saved slugs. They can still run a `DROP` (§8).
- `POST /api/v1/queries/test`. It only opens a connection and never runs the query, so it can answer 200 for a query
  that `queries/run` rejects.
- Non-SQL drivers (mongo, redis, influx, rethink and others). They are logged but not checked, because sqlglot does not
  parse their languages (§8).
- Side effects inside functions called from a `SELECT` (§7).
- A setting or role that bypasses the guard.

---

## Governing Decisions

Decision audit not configured in this repository.

---

## 2. Architectural Design

### Overview

A new module, `querysource/queries/readonly.py`, exposes `ensure_read_only(query, driver)`. `Executor.query()` calls it
after resolving the datasource or driver and before `db.connection()`. It then writes the DEBUG line and runs the query.
The query text is never rewritten: what the caller sent is what runs.

**Allowed statements.** Every statement in the text must be one of:

| Statement | sqlglot node |
|---|---|
| `SELECT`, `WITH … SELECT`, `UNION`/`INTERSECT`/`EXCEPT`, parenthesized select | `exp.Query` |
| `SHOW` | `exp.Show`, or `exp.Command` named `SHOW` |
| `DESCRIBE`, and MySQL `EXPLAIN` | `exp.Describe` without `ANALYZE` style |
| `EXPLAIN` in other dialects, optionally with `VERBOSE`, `QUERY PLAN` or `(options)` | `exp.Command` named `EXPLAIN`, without `ANALYZE`, whose remaining text parses to `exp.Query` |

An allowed statement is still rejected if its tree contains a write: `exp.DDL`, `exp.DML`, `exp.Drop`, `exp.Alter`,
`exp.TruncateTable`, `exp.Into` or `exp.Command`. This covers `WITH d AS (DELETE …) SELECT` and `SELECT … INTO`.

**Responses.**

| Case | Exception | HTTP |
|---|---|---|
| Statement is not read-only | `QueryNotAllowed` (new) | 403 |
| SQL cannot be parsed, is empty or contains only comments, or is not a string on a SQL driver | `ParserError` | 400 |

**Which driver decides the dialect.** `Query.driver` defaults to `pg` even when the payload names a datasource, so the
guard uses `source.driver` for datasources and `self._query.driver` otherwise.

**Logging.** One DEBUG line per executed query, on the executor's `QS.Executor` logger: driver, datasource, parameter
**names** and the query with `%r`. Parameter values are left out because they can hold personal data, and `%r` keeps the
entry on one line. A rejection writes one WARNING with driver, datasource and reason, without the query text.

### Component Diagram
```
POST /api/v1/queries/run
  └─ QueryExecutor.query ── PBAC (_enforce_payload)
       └─ Executor.query
            ├─ datasource() / default_driver()   (no connection yet)
            ├─ ensure_read_only(query, driver) ──→ 403 / 400 + WARNING
            ├─ DEBUG log
            └─ db.connection() → db.query()
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `Executor.query` | modifies | only caller is `QueryExecutor.query` |
| `QueryExecutor.query` | unchanged | already maps `QueryException.code` to the HTTP status |
| `querysource.semantic.dialects` | reuses | `DRIVER_DIALECTS`, `NON_SQL_DRIVERS` |

`querysource.interfaces.guarded_sql` is not reused: it is PostgreSQL-only, needs the Rust extension and serves
destinations that are meant to write. The request also names sqlglot.

### Data Models
None.

### New Public Interfaces
See the Module 1 skeleton.

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Read-only guard | yes | §2 tables, §3 skeleton, §4 corpus | |
| M2: Executor integration | yes | call order, log format and levels | |
| M3: Dependency and docs | yes | §6 edit sites | |

### Module 1: Read-only guard
- **Path**: `querysource/queries/readonly.py` (new), `querysource/exceptions.py` (modify)
- **Responsibility**: Classify a query and raise when it is not a read.
- **Depends on**: none (sqlglot is already in the development environment)
- **Interface Skeleton**:
  ```python
  # querysource/exceptions.py
  class QueryNotAllowed(QueryException):  # QueryException verified: querysource/exceptions.py:6
      """The statement is not permitted on this endpoint (HTTP 403)."""
      default_code = 403

  # querysource/queries/readonly.py
  import sqlglot
  from sqlglot import exp
  from sqlglot.errors import SqlglotError
  from ..exceptions import ParserError, QueryNotAllowed
  from ..semantic.dialects import DRIVER_DIALECTS, NON_SQL_DRIVERS  # verified: querysource/semantic/dialects.py:6,16

  READONLY_DIALECTS: dict[str, str]
  """DRIVER_DIALECTS plus postgres→postgres, clickhouse→clickhouse, aioch→clickhouse, athena→athena."""

  UNCHECKED_DRIVERS: frozenset[str]
  """NON_SQL_DRIVERS minus {cassandra, scylladb}, plus {couchbase, couchdb, dynamodb, memcached}."""

  def ensure_read_only(query: str | dict | None, driver: str) -> None:
      """Return None when every statement only reads.

      Returns immediately for UNCHECKED_DRIVERS. Drivers without a mapped dialect,
      cassandra and scylladb included, use sqlglot's default dialect.

      Raises:
          QueryNotAllowed: a statement is not read-only (403); the message names the statement type.
          ParserError: unparseable, empty or non-string SQL (400).
      """
  ```
- **Rules**:
  - Catch `SqlglotError`, `ValueError` and `RecursionError` from `sqlglot.parse`; all become `ParserError`. Build the
    message from `errors[0]` (description, line, col) when present: `str(exc)` contains terminal color codes and the SQL.
  - Ignore `None` and `exp.Semicolon` results; if nothing else is left, raise `ParserError`.
  - On the `mysql` dialect, raise `QueryNotAllowed` if the text contains `/*!` or `/*M!`. MySQL and MariaDB execute those
    comments, and sqlglot discards them.
  - For CQL, remove a trailing `ALLOW FILTERING` from the text being checked, never from the text being run.
  - Set the `sqlglot` logger to ERROR, as `handlers/executor.py:18` does for `pymongo`. Otherwise sqlglot logs the SQL at
    WARNING each time it falls back to `Command`.

### Module 2: Executor integration
- **Path**: `querysource/queries/executor.py` (modify)
- **Responsibility**: Call the guard and write the log lines.
- **Depends on**: Module 1 (`ensure_read_only`)
- **Interface Skeleton**:
  ```python
  from .readonly import ensure_read_only

  class Executor(BaseQuery):       # verified: querysource/queries/executor.py:8
      async def query(self):       # verified: querysource/queries/executor.py:113; signature unchanged
          """After the `db is None` check (line 133) and before the `try` at line 138:
          guard, then DEBUG log."""

      def _guard_query(self, driver: str) -> None:
          """Run ensure_read_only; on rejection log one WARNING and re-raise."""
  ```
- **Rules**:
  - Bind the source at line 123 (`source, db = …`) to read `source.driver`. Do not reassign the local `driver`: the
    influx, rethink and mongo branches depend on it.
  - Stay outside the `try` at line 138, whose handler turns every `QueryException` into a 400.
  - Log before the mongo branch, which pops keys from the query dict.
  - Format: `"queries/run driver=%s datasource=%s parameters=%s query=%r"`, with lazy arguments and sorted names.

### Module 3: Dependency and documentation
- **Path**: `pyproject.toml`, `uv.lock`, `CHANGES.rst`, `docs/QUERYSOURCE_DIALECT.md` (modify)
- **Responsibility**: Make sqlglot a core dependency and document the breaking change.
- **Depends on**: none
- **Contract**: add `"sqlglot>=30.1"` to `[project] dependencies` with `uv add --no-sync`; keep it in the `semantic` extra.
  `CHANGES.rst` lists the allowed statements, the 403 and 400 responses, and the unchecked drivers.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_allows_reads` | M1 | accepted corpus below |
| `test_rejects_non_reads` | M1 | rejected corpus → `QueryNotAllowed`, code 403 |
| `test_rejects_unparseable` | M1 | empty, comment only, broken syntax, open string, 3000 nested parentheses, dict on `pg` → `ParserError`, code 400 |
| `test_mysql_executable_comments` | M1 | `/*!50000 DROP TABLE t */` and the `/*M!` form → 403 on `mysql` and `mariadb` |
| `test_cql` | M1 | `SELECT … ALLOW FILTERING` passes; `DROP KEYSPACE k` → 403 |
| `test_unchecked_drivers` | M1 | mongo dict and rethink string return without parsing |
| `test_parser_message_is_clean` | M1 | no escape codes in the message |
| `test_query_not_allowed_code` | M1 | default code 403, added to `tests/test_exception_codes.py` |

Accepted corpus: `SELECT 1`; `SELECT 1; -- end`; `SELECT 1; SELECT 2`; CTE; `UNION`; `SHOW x`; `EXPLAIN` plain,
`(FORMAT JSON)` and `VERBOSE`; `SELECT 'DROP TABLE t'`; `SELECT drop_date FROM t -- DROP`; `$1` and `%s` parameters;
MySQL `SHOW TABLES`, `DESCRIBE t`, `EXPLAIN SELECT 1`; T-SQL `SELECT TOP 5 * FROM [a].[b] WITH (NOLOCK)`; SQLite
`EXPLAIN QUERY PLAN SELECT 1`.

Rejected corpus: `DROP` (also `drop/**/table t`), `ALTER TABLE`, `ALTER SYSTEM`, `TRUNCATE`, `DELETE`, `UPDATE`, `INSERT`,
`MERGE`, `CREATE`, `GRANT`, `COPY`, `SET`, `VACUUM`, `CALL`, `DO`, `PREPARE`; `SELECT 1; DROP TABLE t`;
`WITH d AS (DELETE … RETURNING *) SELECT`; `SELECT * INTO x`; `EXPLAIN ANALYZE` and `EXPLAIN (ANALYZE, BUFFERS)`;
`EXPLAIN DROP TABLE t`; T-SQL `EXEC('…')`, `sp_executesql`, `IF … DROP`; BigQuery `EXECUTE IMMEDIATE` and `EXPORT DATA`;
SQLite `ATTACH` and `PRAGMA`.

### Integration Tests

| Test | Description |
|---|---|
| `test_run_rejects_drop` | HTTP POST with `DROP TABLE t` → 403; the fake `db.connection` is never called |
| `test_run_rejects_unparseable` | HTTP POST with broken SQL → 400; no connection |
| `test_run_select_logs_debug` | `SELECT` → 200; one DEBUG record with the query and parameter names, no parameter values |
| `test_rejection_logs_warning` | one WARNING without the query text, and no DEBUG execution record |
| `test_datasource_driver_selects_dialect` | a `sqlserver` datasource with no `driver` in the payload accepts `SELECT TOP 5 * FROM [a].[b]` |

### Validation Contract

tests:
- tests/test_queries_readonly.py
- tests/handlers/test_queryexecutor_readonly.py
- tests/handlers/test_queryexecutor_pbac_smoke.py
- tests/integration/test_pbac_enforcement.py
- tests/test_exception_codes.py
markers: none

### Test Data / Fixtures

Patch `Executor.default_driver` to return `('asyncdb', fake_db)` and `Executor.datasource` to return
`(source, fake_db)`. No live database is needed.

---

## 5. Acceptance Criteria

- [ ] `DROP` and `ALTER` sent to `POST /api/v1/queries/run` on any SQL driver return 403 and open no connection.
- [ ] Every other statement outside the §2 allowed table also returns 403.
- [ ] SQL that sqlglot cannot parse returns 400 and opens no connection.
- [ ] Multi-statement text is rejected if any statement is not a read.
- [ ] Each executed query produces one DEBUG line with driver, datasource, parameter names and query, and no parameter values.
- [ ] Each rejected query produces one WARNING without the query text.
- [ ] The dialect comes from the datasource's driver when the payload names a datasource.
- [ ] The text sent to the database is identical to the text received.
- [ ] `import querysource.queries.executor` works in an install without the `semantic` extra.
- [ ] `CHANGES.rst` announces that writes through `queries/run` stop working.
- [ ] All tests in the Validation Contract pass, and `ruff check` reports no new findings in the changed files.

---

## 6. Codebase Contract

### Verified Imports
```python
from querysource.exceptions import ParserError, QueryError, QueryException      # exceptions.py:109,49,6
from querysource.semantic.dialects import DRIVER_DIALECTS, NON_SQL_DRIVERS      # dialects.py:6,16; does not import sidemantic
from querysource.queries.executor import Executor                               # executor.py:8
from querysource.handlers.executor import QueryExecutor                         # handlers/executor.py:20
import sqlglot                                                                  # 30.30.0 in .venv, 30.29.0 in uv.lock
from sqlglot import exp
from sqlglot.errors import SqlglotError                                         # base of ParseError and TokenError
```

### Existing Class Signatures
```python
# querysource/queries/executor.py
class Executor(BaseQuery):                       # line 8
    def start(self, data): ...                   # line 57, sets self._query
    async def dry_run(self): ...                 # line 66, never runs the query
    async def query(self): ...                   # line 113

# querysource/queries/models.py
class Query(BaseModel):                          # line 11, strict
    driver: str = 'pg'                           # line 14
    datasource: str = None                       # line 15
    query: Union[str, dict]                      # line 16
    parameters: dict                             # line 18

# querysource/interfaces/queries.py
self._logger = logging.getLogger(f'QS.{type(self).__name__}')   # line 79, "QS.Executor" here

# querysource/interfaces/connections.py
async def default_driver(self, driver, session=None, app=None)  # line 200, returns (driver_type, db)
async def datasource(self, name='default', session=None, app=None)  # line 410, returns (source, db)
```

Route: `querysource/services.py:211` maps `POST /api/v1/queries/run` to `QueryExecutor.query`.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `ensure_read_only` | `Executor.query` | function call | `querysource/queries/executor.py:133-138` |
| `QueryNotAllowed` | `QueryExecutor.query` | `except (QueryError, QueryException)` | `querysource/handlers/executor.py:196` |

### Does NOT Exist (Anti-Hallucination)
- An `"ansi"` dialect in sqlglot: `dialect_for_driver` returns that name, but `sqlglot.parse(read="ansi")` raises
  `ValueError`. Use `None`.
- A Cassandra or CQL dialect in sqlglot.
- `exp.Explain`: `EXPLAIN` is `exp.Command`, or `exp.Describe` in MySQL.
- `exp.Select` as a subclass of `exp.DDL` or `exp.DML`: it is `exp.Query` only.
- `Query.slug`: the model is strict and has no such field.
- sqlglot in the core dependencies: today it is only in the `semantic` extra (`pyproject.toml:185`).
- A `wiki/` directory.

### Edit Sites (Blueprint Anchors)

Verified against: `19a43594`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/queries/readonly.py` | CREATE | — | — | — |
| `querysource/exceptions.py` | MODIFY | `class RawQueryPlaceholderError(ParserError):` | `exceptions.py:113` | 1 |
| `querysource/queries/executor.py` | MODIFY | `from .base import BaseQuery` | `executor.py:5` | 1 |
| `querysource/queries/executor.py` | MODIFY | `        driver = 'default'` + next 2 lines (`if datasource := …`, `_, db = await self.datasource(datasource)`) | `executor.py:121-123` | 1 |
| `querysource/queries/executor.py` | MODIFY | `        if db is None:` (insert after its `raise`) | `executor.py:133` | 1 |
| `pyproject.toml` | MODIFY | `    "pydantic>=2,<3",` | `pyproject.toml:118` | 1 |
| `uv.lock` | MODIFY | regenerated by `uv` | — | — |
| `CHANGES.rst` | MODIFY | `Unreleased` | `CHANGES.rst:1` | 1 |
| `docs/QUERYSOURCE_DIALECT.md` | MODIFY | `POST /api/v1/queries/run` (table row; add the restriction below the table) | `QUERYSOURCE_DIALECT.md:59` | 1 |
| `tests/test_exception_codes.py` | MODIFY | `    (exc.DataNotFound, 404),` | parametrized list | 1 |
| `tests/test_queries_readonly.py` | CREATE | — | — | — |
| `tests/handlers/test_queryexecutor_readonly.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Decide on the parsed tree, not on keywords: `SELECT 'DROP TABLE t'` is valid. The only text checks are the MySQL
  executable comments, the `EXPLAIN` options and the CQL suffix.
- Default to rejecting. An unknown node type is not allowed.

### Known Risks / Gotchas
- **Breaking change.** Clients that write, call stored procedures (`EXEC`, `CALL`) or run `SET` or `PRAGMA` through this
  endpoint get 403.
- **Valid SQL can be rejected.** sqlglot does not cover every vendor extension. CQL `PER PARTITION LIMIT` fails to parse,
  and drivers without a mapped dialect (`jdbc`, `odbc`, `sa`) are parsed with the default one.
- **Functions can still write.** `SELECT dblink_exec('c', 'DROP TABLE t')` is a `SELECT` to any parser. The guard is one
  layer; a read-only database role is what closes this gap.
- **MySQL comments in literals.** A literal that contains `/*!` is rejected too. This is accepted.
- **Literals reach the log.** At DEBUG the query is logged in full, with any personal data written inline.
- **Cost.** Parsing is synchronous; a 500-column `SELECT` took about 8 ms.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `sqlglot` | `>=30.1` | statement classification; moves from the `semantic` extra to core |

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec.
- **Module dependency graph**: M2 → M1 (imports `ensure_read_only`). M3 has no code dependency and can run alongside M1.
- **Shared files**: none between modules.
- **Exclusive resources**: M3 regenerates `uv.lock`, so its task is `parallel: false`. No Cython or Rust rebuild.
- **Cross-feature dependencies**: none. FEAT-185 also edits `CHANGES.rst` under `Unreleased`; expect a trivial conflict.

---

## Consequences

Decision audit not configured in this repository.

---

## 8. Open Questions

- [x] Which statements are blocked? — *Resolved by Jesus Lara, 2026-12-24*: read-only; everything outside the allowed list is rejected.
- [x] What happens when sqlglot cannot parse the query? — *Resolved by Jesus Lara, 2026-12-24*: reject with 400.
- [x] Which endpoints are covered? — *Resolved by Jesus Lara, 2026-12-24*: only `queries/run`.
- [ ] Should a follow-up cover `/api/v2/test/queries` and inline `/api/v3/queries`, which can still run a `DROP`? — *Owner: Jesus Lara (not blocking)*
- [ ] Do non-SQL drivers need their own check? RethinkDB is the most exposed: its query is run with Python `eval` (`executor.py:159`). — *Owner: Jesus Lara (not blocking)*

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document for this feature)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none`. The repository has no `wiki/` tree. The documentation is `CHANGES.rst` and `docs/QUERYSOURCE_DIALECT.md` (Module 3).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-24 | Jesus Lara | Initial draft |
