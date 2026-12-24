# TASK-968: Redact credentials in every datasource response

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-964
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 7. GET is redacted, but PUT and POST return the stored record, their errors echo the attributes, and
`check_credentials` returns the submitted parameters. `_redact_datasource` also misses some shapes (spec §2).

Two leaks were found while planning, and are covered here because the spec requires that no datasource endpoint returns a secret:
- `test_connection` returns `cls.get_parameters()`. For cloud drivers that includes `url`, built as `{protocol}://{username}:{password}@...`.
  The same `url` is stored in `params`, so GET returns it too.
- `ValidationError.payload` contains the submitted value of each invalid field (verified).

---

## Scope

- Make `_redact_datasource` recursive and case-insensitive, and mask passwords inside any string of `credentials`, `params` and `dsn`.
- Redact the success responses of `put` and `post`.
- Stop echoing attributes, payloads and exception text in the error responses of `put` and `post`.
- Redact the responses of `check_credentials` and `test_connection`.
- Add the tests to `tests/unit/test_datasource_redaction.py`.

**NOT in scope**: encrypting stored credentials; GET status codes and shape; the DELETE messages, which contain no attributes; unrelated bugs in these handlers.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/datasources/handlers/datasource.py` | MODIFY | Redaction helpers and responses |
| `querysource/datasources/handlers/utils.py` | MODIFY | Redact driver test responses |
| `tests/unit/test_datasource_redaction.py` | MODIFY | Gap and response tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
from querysource.datasources.handlers.datasource import DatasourceView, _redact_datasource, _SECRET_KEYS   # datasource.py:186,48,37
from querysource.datasources.handlers.utils import DatasourceDrivers     # utils.py:9
```

### Existing Signatures to Use
```python
# querysource/datasources/handlers/datasource.py
_SECRET_KEYS: frozenset[str]                      # line 37
_DSN_USERINFO_RE = re.compile(...)                # line 45
def _redact_datasource(record: dict) -> dict:     # line 48; signature fixed
# get() calls it as _redact_datasource(item if isinstance(item, dict) else item.to_dict())   # lines 368-373
# DataSource.to_dict() keeps UUID and datetime values, which json_response serializes
# navigator BaseHandler.error(response=dict, exception=None, status=400): RAISES the HTTP exception,
#   and adds str(exception) to the body as "reason" when exception= is passed
# querysource/datasources/handlers/utils.py
async def check_credentials(self, request): ...   # line 55; "args": params at 83
async def test_connection(self, request): ...     # line 91; cls.get_parameters() at 139, 160, 171, 181
```

### Does NOT Exist
- ~~`DataSource.redacted()`~~ or any redaction in the model
- ~~a logging-only `exception=` argument~~: `self.error(exception=err)` puts the exception text in the response
- ~~`ValidationError` as a subclass of `ValueError`~~: it derives from `ModelException`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/datasources/handlers/datasource.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/datasources/handlers/utils.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/unit/test_datasource_redaction.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/datasources/handlers/datasource.py#_redact_datasource",
    "sym:querysource/datasources/handlers/datasource.py#DatasourceView.put",
    "sym:querysource/datasources/handlers/datasource.py#DatasourceView.post",
    "sym:querysource/datasources/handlers/utils.py#DatasourceDrivers.check_credentials",
    "sym:querysource/datasources/handlers/utils.py#DatasourceDrivers.test_connection"
  ]
}
```

---

## Implementation Notes

- Keep the markers: `(hidden)` for secret keys and `****` inside strings.
- `credentials` is itself in `_SECRET_KEYS`. At the top level it must be redacted **inside**, not replaced; nested, it is replaced.
- The mask is greedy up to the **last** `@`: passwords are formatted into DSNs without escaping, so they may contain `@`, `/` or `?`. In a DSN
  with an `@` in its query string it hides more than needed, which is the safe direction.
- Do not log the text of database exceptions here. asyncpg appends `Failing row contains (...)`, which includes the credentials. Log the
  exception class instead.
- Keep the current status code of every branch.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Replace the helpers. *Why*: every response depends on them.
2. Redact the PUT and POST success responses.
3. Replace the error responses as listed. *Why*: the body must name the datasource and the invalid fields only.
4. Redact `utils.py`.
5. Add the tests.

### `querysource/datasources/handlers/datasource.py` (MODIFY), helpers
```python
# occurrences: 1 (verified: grep -cF '"passphrase", "auth_token", "bearer", "credential", "credentials",' <file>)
# AFTER — insert below that line, inside _SECRET_KEYS (verified: datasource.py:40)
    "access_key", "secret_key",

# occurrences: 1 (verified: grep -cF '_DSN_USERINFO_RE = re.compile' <file>)
# REPLACE that line and its comment (verified: datasource.py:43-45)
# "://user:secret@" up to the LAST "@": raw passwords may contain "@", "/" or "?".
_DSN_USERINFO_RE = re.compile(r"(://)([^:@/]*):(.*)@", re.DOTALL)
# "password=secret" in libpq, ODBC and URL query strings.
_DSN_SECRET_PARAM_RE = re.compile(
    r"\b(password|passwd|pwd|secret|token|api_key|access_token|client_secret|secret_key|access_key)"
    r"(\s*=\s*)('[^']*'|\{[^}]*\}|[^&;\s]+)",
    re.IGNORECASE,
)


def _mask_text(text: str) -> str:
    """Mask passwords embedded in a DSN, URL or connection string."""
    masked = _DSN_USERINFO_RE.sub(r"\1\2:****@", text)
    return _DSN_SECRET_PARAM_RE.sub(r"\1\2****", masked)


def _redact_value(value):
    """Return a redacted copy of a nested value; dict keys are matched case-insensitively."""
    if isinstance(value, dict):
        return {
            k: "(hidden)" if str(k).lower() in _SECRET_KEYS else _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_value(v) for v in value]
    return _mask_text(value) if isinstance(value, str) else value

# occurrences: 1 (verified: grep -cF 'def _redact_datasource(record: dict) -> dict:' <file>)
# REPLACE the body below the docstring (verified: datasource.py:65-81); update the docstring to match
    out = dict(record)
    for field in ("credentials", "params", "dsn"):
        if field in out:
            out[field] = _redact_value(out[field])
    return out


def _redact_result(result):
    """Redact a model or dict returned by a write; other results pass through."""
    if hasattr(result, "to_dict"):
        result = result.to_dict()
    return _redact_datasource(result) if isinstance(result, dict) else result


def _invalid_fields(error: Exception) -> list[str]:
    """Return only the names of the fields rejected by a ValidationError."""
    payload = getattr(error, "payload", None)
    return sorted(str(k) for k in payload) if isinstance(payload, dict) else []
```
**Why**: a new container is built at every level, so the stored record is never mutated.

### `querysource/datasources/handlers/datasource.py` (MODIFY), responses
Line numbers are from `57035424`; TASK-964 shifts them by a few lines.
```python
# PUT success — occurrences: 1 (verified: grep -cF 'response=datasource,' <file>), datasource.py:559
                    response=_redact_result(datasource),

# POST success — `response=result,` occurs twice (374, 818). Use the one followed by `status=status`:
                    return self.json_response(
                        response=_redact_result(result),
                        status=status
                    )

# get_driver ValueError, in put (479-485) and post (703-709):
                response={"error": "Invalid datasource definition."},

# get_driver ValidationError, in put (486-493) and post (710-717): replace both keys
                response={"error": "Invalid driver information.", "fields": _invalid_fields(ex)},

# DataSource construction errors: put 518-525 and 527-533, post 786-792 and 794-801.
# FILL IN: message "Invalid datasource <name>", with "fields": _invalid_fields(ex) for ValidationError.
#   Take the name from data.get("name"), never from `attributes`, which may be unbound. Drop exception=.

# PUT insert error, duplicate key (565-571):
                    response={"error": f"Duplicate datasource: {datasource.name}"},
# PUT insert error, generic (573-579) — the current response is a set, not a dict:
                log.error("Datasource insert failed: %s", type(err).__name__)
                    response={"error": "Error inserting datasource."},
# Both: drop exception=err.

# POST 409 responses (762-768 and 822-828):
# FILL IN: drop "error": str(ex), keep "message", and log type(ex).__name__ as above.
```
**Why**: `exception=` copies the exception text into the body as `reason`, so it must go everywhere a record is involved.

### `querysource/datasources/handlers/utils.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ...exceptions import DriverException' <file>)
# AFTER — insert below that import (verified: utils.py:6)
from .datasource import _mask_text, _redact_value

# occurrences: 1 (verified: grep -cF '"args": params' <file>), utils.py:83
            "args": _redact_value(params)

# `"params": cls.get_parameters(),` occurs 4 times (139, 160, 171, 181): replace ALL of them
                    "params": _redact_value(cls.get_parameters()),
# `"errors": str(ex)` occurs 3 times (141, 162, 173): replace ALL of them
                    "errors": _mask_text(str(ex))
# `"errors": errors` occurs once (183)
            "errors": _mask_text(str(errors)) if errors else errors

# `f'Error parsing Connection parameters: {err}',` occurs twice (70, 106), each followed by `exception=err,`.
# REPLACE both pairs of lines with this one:
                f'Error parsing Connection parameters for driver: {driver}',
```
**Why**: `params` here is flat driver input, so `_redact_value` treats it like a credentials dict and masks `dsn` as a string.
`datasource.py` does not import `utils.py`, so there is no import cycle.

### FILL IN checklist
- [ ] `put` and `post`: `DataSource` construction errors; bounded by "name the datasource and the invalid fields only" (spec §3 M7)
- [ ] `post`: the two 409 responses; bounded by the same rule
- [ ] `tests/unit/test_datasource_redaction.py`: test bodies; bounded by spec §4 M7 rows

---

## Acceptance Criteria

- [ ] Every gap listed in spec §2 is closed, without mutating the input
- [ ] A marker password is absent from every PUT, POST, `check_credentials` and `test_connection` response, for success and every error branch
- [ ] A URL with credentials inside `params` is masked, also in GET
- [ ] Status codes are unchanged, and existing redaction tests pass
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/unit/test_datasource_redaction.py -q`
- `pytest tests/integration/test_datasource_endpoint.py -q`
- `pytest tests/datasources/test_datasource_view_write_gate.py -q`

---

## Test Specification

```python
# tests/unit/test_datasource_redaction.py
# occurrences: 1 (verified: grep -cF 'def test_redacts_combined_record():' <file>)
# BEFORE — insert above that test (verified: test_datasource_redaction.py:188)
def test_redaction_gaps():
    """FEAT-185: key case, nesting, params, embedded URLs and awkward DSNs."""
    rec = _make_record(
        credentials={"Password": "MARK", "nested": {"token": "MARK", "items": [{"SECRET_KEY": "MARK"}]}},
        params={"password": "MARK", "url": "http://u:MARK@h:80/", "host": "h"},
        dsn="postgres://u:MA@RK/x@db.host/db",
    )
    out = _redact_datasource(rec)
    assert "MARK" not in str(out)
    assert out["dsn"] == "postgres://u:****@db.host/db"
    assert out["params"]["host"] == "h"
    assert rec["credentials"]["nested"]["token"] == "MARK"


@pytest.mark.parametrize("dsn", [
    "postgres://:MARK@h/db",
    "host=h password=MARK user=u",
    "Driver={x};PWD={MARK 1};UID=u",
    "postgres://h/db?password=MARK&x=1",
])
def test_dsn_variants_masked(dsn):
    assert "MARK" not in _redact_datasource(_make_record(dsn=dsn))["dsn"]


# FILL IN: test_responses_have_no_secret. Call the undecorated logic with an allowed session, as in
#   tests/datasources/test_datasource_view_write_gate.py, with DataSource.insert / update / get patched:
#   PUT: success, invalid port, ValidationError, duplicate key, generic insert error whose text contains the marker
#   POST: insert, update, invalid data, ProviderError whose text contains the marker
#   check_credentials: success and invalid parameters; test_connection: success and connection error
#   Assert that the marker is absent from every response body.
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-968 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 417.3s · Tokens: n/a. No review corrections. Merge-tier validation green. The DSN mask extends to the last '@' of the whole string (over-masks rather than leaks).

**Deviations from spec**: none
