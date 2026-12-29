# TASK-981: OData package and error envelope

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. Creates the `querysource/odata` package and its single exception type. Every other OData module raises `ODataError`, and the handler turns it into the OData error body.

---

## Scope

- Create the package `querysource/odata` exporting `ODataError` and `ERROR_STATUS`.
- Implement `ODataError` with `kind`, `message`, `target`, `status`, `to_dict()` and `from_qsurl()`.
- Create the test package `tests/odata` and `tests/odata/test_errors.py`.

**NOT in scope**: HTTP responses (TASK-987), any other export of the package (TASK-991 adds them).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/__init__.py` | CREATE | Package marker, exports ODataError |
| `querysource/odata/errors.py` | CREATE | ODataError and ERROR_STATUS |
| `tests/odata/__init__.py` | CREATE | Test package marker (empty) |
| `tests/odata/test_errors.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from querysource.exceptions import QueryException   # verified: querysource/handlers/qsurl.py:11 (class at exceptions:6)
from querysource.qsurl.errors import QSUrlError     # verified: querysource/qsurl/errors.py:11
```

### Existing Signatures to Use
```python
# querysource/qsurl/errors.py
ERROR_KINDS: tuple[str, ...] = ("parse", "lower", "unsupported", "cost")   # line 8
class QSUrlError(QueryException):                                          # line 11
    # attributes: .kind, .message ; to_dict() at line 77
    # (unverified — check before use: the exact attribute holding the kind; read lines 11-40)
```

### Does NOT Exist
- ~~`querysource/odata/`~~ — created here
- ~~`ODataError.response()`~~ — responses are built by `payload.error_response` (TASK-987)
- ~~an `"auth"` kind~~ — the kinds are exactly the eight keys of `ERROR_STATUS`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/__init__.py",
      "action": "CREATE"
    },
    {
      "path": "querysource/odata/errors.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/__init__.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/test_errors.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/qsurl/errors.py#QSUrlError"
  ]
}
```

---

## Implementation Notes

- Google-style docstrings and type hints.
- `message` must be client-safe: never include SQL, driver text or credentials.
- An unknown `kind` raises `ValueError` at construction.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Write `errors.py` — *why*: the kinds and statuses are fixed by the spec and consumed by seven tasks.
2. Write `__init__.py` exporting only the error symbols — *why*: exporting parser or schema here would import modules that do not exist yet.
3. Write the tests.

### `querysource/odata/errors.py` (CREATE)
```python
"""Client-safe OData failures and their HTTP statuses."""
from __future__ import annotations

from ..exceptions import QueryException
from ..qsurl.errors import QSUrlError

ERROR_STATUS: dict[str, int] = {
    "parse": 400, "unsupported": 501, "cost": 400, "not_found": 404, "schema": 500,
    "unauthorized": 401, "forbidden": 403, "execution": 500,
}
_QSURL_KINDS: dict[str, str] = {"parse": "parse", "lower": "parse", "unsupported": "unsupported", "cost": "cost"}


class ODataError(QueryException):
    """Client-safe OData failure.

    Args:
        kind: A key of ERROR_STATUS.
        message: Text safe to return to the client.
        target: Optional name of the offending option or property.

    Raises:
        ValueError: When kind is not a key of ERROR_STATUS.
    """

    def __init__(self, kind: str, message: str, *, target: str | None = None) -> None:
        if kind not in ERROR_STATUS:
            raise ValueError(f"unknown OData error kind: {kind!r}")
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.target = target

    @property
    def status(self) -> int:
        """HTTP status for the kind."""
        return ERROR_STATUS[self.kind]

    def to_dict(self) -> dict:
        """Return {"error": {"code", "message"[, "target"]}}."""
        error: dict[str, str] = {"code": self.kind, "message": self.message}
        if self.target is not None:
            error["target"] = self.target
        return {"error": error}

    @classmethod
    def from_qsurl(cls, err: QSUrlError) -> "ODataError":
        """Map a QSUrlError: parse/lower -> parse, unsupported -> unsupported, cost -> cost."""
        # FILL IN: read the kind and message attributes of QSUrlError (verify their names at
        # querysource/qsurl/errors.py:11-40) — an unmapped kind becomes "parse".
        raise NotImplementedError
```
**Why**: The spec fixes the eight kinds and the envelope. `super().__init__(message)` must match `QueryException`'s constructor: check it at `querysource/exceptions` line 6 and adapt the call only.

### `querysource/odata/__init__.py` (CREATE)
```python
"""OData v4 front-end over the qsurl IR (FEAT-188)."""
from .errors import ERROR_STATUS, ODataError

__all__ = ("ERROR_STATUS", "ODataError")
```
**Why**: Minimal exports; TASK-991 extends them once parser and schema exist.

### FILL IN checklist
- [ ] `errors.py::ODataError.from_qsurl` — attribute names of `QSUrlError`; unmapped → `parse`
- [ ] `errors.py::ODataError.__init__` — confirm `QueryException` accepts one positional message
- [ ] `tests/odata/test_errors.py` — the cases below

---

## Acceptance Criteria

- [ ] Every key of `ERROR_STATUS` gives its status; an unknown kind raises `ValueError`.
- [ ] `to_dict()` omits `target` when it is `None`.
- [ ] `from_qsurl` maps the four qsurl kinds as specified.
- [ ] `from querysource.odata import ODataError` works.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_errors.py -q`

---

## Test Specification

```python
# tests/odata/test_errors.py
import pytest
from querysource.odata import ERROR_STATUS, ODataError
from querysource.qsurl.errors import QSUrlError

@pytest.mark.parametrize("kind,status", sorted(ERROR_STATUS.items()))
def test_error_envelope(kind, status):
    err = ODataError(kind, "msg", target="$filter")
    assert err.status == status
    assert err.to_dict() == {"error": {"code": kind, "message": "msg", "target": "$filter"}}

# also: test_no_target_omitted, test_unknown_kind_raises, test_from_qsurl (four kinds)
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
   `parrot sdd task close TASK-981 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-981
- Feature: querysource-powerbi
- Implementation SHA: cdcd0d83f34a3aa4e4ee264edced4592d836a4ab
- Closed at (UTC): 2026-12-29T12:58:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | red on tests/auth/test_service_apikey.py and tests/test_query_log.py, files this feature does not touch (issue:3b86ce370b7e); task tier 14 passed |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 100s · Tokens: n/a |
