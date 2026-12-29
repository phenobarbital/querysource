---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, read-only, sql]
docs:
  policy: none
  pages: []
---

# Feature Specification: Fail-closed read-only guard for ad-hoc SQL

**Feature ID**: FEAT-193
**Date**: 2026-12-29
**Author**: sdd-fix (agent:sdd-fix:dfc8dddd) for Jesus Lara
**Status**: approved
**Target version**: 5.5.x

> Written by `/sdd-fix --top 5` from ledger issues: `issue:e7ff57a0e1a0`, `issue:430e292da766`.

---

## 1. Motivation & Business Requirements

### Problem Statement

`ensure_read_only` guards `queries/run`. A driver with no mapped dialect (`jdbc`, `odbc`, `sa`, any other configured name) is parsed with
sqlglot's default dialect. That is not a proof: `SELECT 1 /*!50000 INTO OUTFILE '/tmp/x' */` parses there as a plain `Select`, but a
MySQL server behind the driver runs the comment. Four smaller defects were found in the same review.

### Goals

- G1. A driver whose SQL dialect is unknown is refused, not guessed.
- G2. An operator can accept a driver explicitly, after giving it a read-only database user.
- G3. The four edge cases of `issue:430e292da766` are fixed.

### Non-Goals

- Proving T-SQL reads: the word list stays a barrier; the real protection is a read-only database user.
- Changing which statements are allowed for mapped dialects.

---

## 2. Architectural Design

### Overview

`ensure_read_only` keeps its signature. A driver is unchecked (non-SQL), mapped (parsed with its dialect), listed by the operator in
`QS_READONLY_ANSI_DRIVERS` (parsed with the default dialect, today's behaviour) or refused with `QueryNotAllowed` (403).

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `Executor._guard_query` | unchanged caller | logs the WARNING for every `QueryException` |

---

## 3. Module Breakdown

### Module 1: Read-only guard
- **Path**: `querysource/queries/readonly.py`, `querysource/conf.py`
- **Responsibility**: fail closed, plus the edge cases.

```python
# querysource/conf.py
QS_READONLY_ANSI_DRIVERS: frozenset[str]  # lower-cased names; empty by default
```

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Read-only guard | R6 | `ensure_read_only` — verified: `querysource/queries/readonly.py:56` | G1, G2, G3 | one setting, one check, four corrections | ~35 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 35

### Worktree Strategy

One task, one worktree.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_unmapped_driver_is_refused` | M1 | `jdbc`, `odbc`, `sa` and an unknown name answer 403 for `SELECT 1` |
| `test_operator_can_accept_a_driver` | M1 | a listed driver is parsed as today |
| `test_edge_cases` | M1 | memcache, `EXPLAIN (SELECT 1)`, long whitespace, unexpected parser error |

### Validation Contract

tests:
- tests/test_queries_readonly.py
- tests/handlers/test_queryexecutor_readonly.py
markers: none

## 5. Acceptance Criteria

- [ ] AC1. A SQL string for a driver that is neither in `UNCHECKED_DRIVERS`, nor in `READONLY_DIALECTS`, nor in `QS_READONLY_ANSI_DRIVERS` raises `QueryNotAllowed`, even for `SELECT 1`.
- [ ] AC2. A driver listed in `QS_READONLY_ANSI_DRIVERS` behaves as every unmapped driver does today; MySQL executable comments (`/*!`, `/*M!`) are refused for it too.
- [ ] AC3. `memcache` and `memcached` are both unchecked drivers.
- [ ] AC4. `EXPLAIN (SELECT 1)` is allowed for `pg`; `EXPLAIN (ANALYZE) SELECT 1` and `EXPLAIN (DELETE FROM t)` are still refused.
- [ ] AC5. The CQL `ALLOW FILTERING` check is linear: 200,000 spaces finish in under one second.
- [ ] AC6. Any exception type raised by sqlglot while parsing or tokenizing becomes `ParserError` (400), so the caller logs its WARNING.
- [ ] AC7. Every test in the Validation Contract passes and `ruff check` passes on the changed files.

---

## 6. Codebase Contract

> Verified against `5cb3a699` (origin/dev, 2026-12-29).

```python
from querysource.queries.readonly import ensure_read_only, UNCHECKED_DRIVERS, READONLY_DIALECTS
from querysource.exceptions import ParserError, QueryNotAllowed
from navconfig import config   # conf.py already uses config.getlist(name, fallback=...)
```

### Does NOT Exist (Anti-Hallucination)

- ~~`QS_READONLY_ANSI_DRIVERS`~~ — created by this feature.
- ~~`tests/unit/test_readonly.py`~~ — the tests live in `tests/test_queries_readonly.py`.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/queries/readonly.py` | MODIFY | `def ensure_read_only` | `querysource/queries/readonly.py:56` | 1 |
| `querysource/queries/readonly.py` | MODIFY | `_CQL_ALLOW_FILTERING = re.compile` | `querysource/queries/readonly.py:35` | 1 |
| `querysource/queries/readonly.py` | MODIFY | `except (SqlglotError, ValueError, RecursionError) as ex:` | `querysource/queries/readonly.py:91` | 1 |
| `querysource/conf.py` | MODIFY | `MEMCACHE_DRIVER = config.get(` | `querysource/conf.py:119` | 1 |

---

## 7. Implementation Notes & Constraints

### Known Risks / Gotchas

- **Behaviour change**: `queries/run` stops working for `jdbc`, `odbc`, `sa` and unlisted SQL drivers until the operator lists them. This is the fix the issue asks for; the 403 message must name the setting's purpose, not the driver's configuration.
- `cockroachdb` speaks the PostgreSQL dialect: map it to `postgres` so that it keeps working.

### External Dependencies

None.

---

## 8. Open Questions

- None.

---

## 9. Design Research Cross-Check

Status: skipped (`/sdd-fix` authors the spec from ledger issues; there is no exploration document).

---

## 10. Documentation

- **Policy**: `none`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-29 | sdd-fix | Initial version from the ledger group |
