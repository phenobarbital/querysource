---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, datasources, redaction]
docs:
  policy: none
  pages: []
---

# Feature Specification: Datasource API: complete secret redaction and safe update errors

**Feature ID**: FEAT-194
**Date**: 2026-12-29
**Author**: sdd-fix (agent:sdd-fix:dfc8dddd) for Jesus Lara
**Status**: approved
**Target version**: 5.5.x

> Written by `/sdd-fix --top 5` from ledger issues: `issue:fb5e4afe1176`, `issue:1a99a3499f25`.

---

## 1. Motivation & Business Requirements

### Problem Statement

The datasource API masks secrets in records and in driver errors with patterns. They miss `https://TOKEN@host`, Oracle's
`user/password@//host` and `{'password': 'x'}` inside exception text. Separately, updating a datasource builds `DataSource(...)` in a `try`
that does not catch `ValidationError`, so the error reaches the framework handler, which may echo the submitted values.

### Goals

- G1. No response of the datasource API contains a stored or submitted secret in the listed shapes.
- G2. An invalid update answers 406 with field names only.

### Non-Goals

- Encrypting stored credentials.
- Changing the response format of a successful request.

---

## 2. Architectural Design

### Overview

Two layers. `_mask_text` learns the missing shapes. When the submitted parameters are known (connection test), their secret values are
also removed literally from the error text, so an unknown driver format cannot leak them. The update path returns the same 406 as the insert path.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatasourceDrivers.test_connection` | caller | passes the submitted secrets to `_mask_text` |

---

## 3. Module Breakdown

### Module 1: Redaction and update errors
- **Path**: `querysource/datasources/handlers/datasource.py`, `querysource/datasources/handlers/utils.py`, `tests/datasources/test_datasource_redaction.py`

```python
def _secret_values(value: object) -> set[str]: ...            # values under _SECRET_KEYS, nested
def _mask_text(text: str, secrets: Collection[str] = ()) -> str: ...
```

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Redaction and update errors | R7 | `_mask_text` — verified: `querysource/datasources/handlers/datasource.py:53`. Nothing collects the submitted secrets: Does NOT Exist `_secret_values` (query: `grep -rn '_secret_values' querysource/`) | G1, G2 | patterns, one private helper, one `except` | ~40 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 0 · est. new LOC 40

### Worktree Strategy

One task, one worktree.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_mask_text_shapes` | M1 | each secret shape is masked and host, user and database stay readable |
| `test_known_secrets_are_removed` | M1 | a submitted password is removed from any error text |
| `test_update_validation_error_is_406` | M1 | field names only, no submitted value |

### Validation Contract

tests:
- tests/datasources/test_datasource_redaction.py
- tests/datasources/test_datasource_view_write_gate.py
- tests/datasources/test_datasource_view_pbac.py
markers: none

## 5. Acceptance Criteria

- [ ] AC1. `https://TOKEN@host/x`, `scott/tiger@//db:1521/orcl`, `{'password': 'x'}` and `{"password": "x"}` are masked by `_mask_text`; so are the shapes it masks today.
- [ ] AC2. Text without secrets is unchanged, including e-mail addresses, `postgres://host/db` and plain paths.
- [ ] AC3. `test_connection` errors never contain a submitted secret value, whatever the driver's format, URL-encoded form included.
- [ ] AC4. `DatasourceView.post` answers 406 with `fields` names when the merged record is invalid; the body contains no submitted value. A plain `ValueError` answers 406 as well.
- [ ] AC5. Error responses that include `str(ex)` in `datasource.py` and `utils.py` are masked.
- [ ] AC6. Every test in the Validation Contract passes and `ruff check` passes on the changed files.

---

## 6. Codebase Contract

> Verified against `5cb3a699` (origin/dev, 2026-12-29).

```python
from querysource.datasources.handlers.datasource import _mask_text, _redact_value, _invalid_fields, _SECRET_KEYS, DatasourceView
from querysource.datasources.handlers.utils import DatasourceDrivers   # methods: check_credentials, test_connection
```

### Does NOT Exist (Anti-Hallucination)

- ~~`_secret_values`~~ — created by this feature.
- ~~tests for `_mask_text`~~ — none exist today.
- ~~`BaseDriver.secret_fields`~~ — there is no such helper; field metadata carries `is_secret`.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/datasources/handlers/datasource.py` | MODIFY | `def _mask_text(text: str) -> str:` | `querysource/datasources/handlers/datasource.py:53` | 1 |
| `querysource/datasources/handlers/datasource.py` | MODIFY | `attributes = {**dt.to_dict(), **data}` | `querysource/datasources/handlers/datasource.py:742` | 1 |
| `querysource/datasources/handlers/utils.py` | MODIFY | `async def test_connection(self, request: web.Request):` | `querysource/datasources/handlers/utils.py:92` | 1 |
| `tests/datasources/test_datasource_redaction.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Known Risks / Gotchas

- `_DSN_USERINFO_RE` is greedy up to the last `@` on purpose: raw passwords may contain `@`, `/` or `?`.
- Literal replacement of very short secrets would mangle the text: skip values shorter than 4 characters and rely on the patterns for them.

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
