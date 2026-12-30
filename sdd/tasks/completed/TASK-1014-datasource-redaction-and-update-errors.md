# TASK-1014: Mask every DSN secret shape and handle ValidationError on update

**Feature**: FEAT-194 — Datasource API: complete secret redaction and safe update errors
**Spec**: `sdd/specs/handlers-datasource-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:fb5e4afe1176`
**Discovered-from**: `issue:1a99a3499f25`

---

## Context

Implements the whole spec.

---

## Scope

- Extend `_mask_text` with the three missing shapes and an optional `secrets` argument.
- Pass the submitted secrets from `test_connection`, and mask every `str(ex)` returned by the two modules.
- Catch `ValidationError` and `ValueError` on the update path of `DatasourceView.post`.
- Add `tests/datasources/test_datasource_redaction.py`.

**NOT in scope**: authentication, group gates and the datasource model.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/datasources/handlers/datasource.py` | MODIFY | Masking and update error |
| `querysource/datasources/handlers/utils.py` | MODIFY | Pass the known secrets |
| `tests/datasources/test_datasource_redaction.py` | CREATE | Unit and handler tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.datasources.handlers.datasource import _mask_text, _redact_value, DatasourceView  # verified: querysource/datasources/handlers/utils.py:8
from datamodel.exceptions import ValidationError  # verified: querysource/datasources/handlers/datasource.py:11
```

### Existing Signatures to Use
```python
# querysource/datasources/handlers/datasource.py
_SECRET_KEYS: frozenset[str]  # line 35
def _mask_text(text: str) -> str:  # line 53
def _redact_value(value):  # line 59
def _invalid_fields(error: Exception) -> list[str]:  # line 87
# querysource/datasources/handlers/utils.py
async def test_connection(self, request: web.Request):  # line 92
```

### Does NOT Exist
- ~~`_secret_values`~~ — you create it.
- ~~a shared redaction module~~ — keep the helpers where they are; `utils.py` imports them.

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
      "path": "tests/datasources/test_datasource_redaction.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/datasources/handlers/datasource.py#_mask_text",
    "sym:querysource/datasources/handlers/datasource.py#DatasourceView.post",
    "sym:querysource/datasources/handlers/utils.py#DatasourceDrivers.test_connection"
  ]
}
```

---

## Implementation Notes

- For handler tests reuse the client fixture pattern of `tests/datasources/test_datasource_view_write_gate.py`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the tests for the current shapes first — *why*: the new patterns must not break them.
2. Extend the patterns, then add the literal removal.
3. Fix `post`.

### `querysource/datasources/handlers/datasource.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _mask_text(text: str) -> str:' querysource/datasources/handlers/datasource.py)
# replace the function at `def _mask_text(text: str) -> str:` (verified: querysource/datasources/handlers/datasource.py:53)
def _secret_values(value: object) -> set[str]:
    """Return the string values stored under secret keys, at any depth."""
    # FILL IN: walk dicts and lists like _redact_value; skip values shorter than 4 characters


def _mask_text(text: str, secrets: Collection[str] = ()) -> str:
    """Mask passwords embedded in a DSN, URL, connection string or printed mapping.

    Args:
        text: Text that may reach a response.
        secrets: Values known to be secret; removed literally, also in URL-encoded form.
    """
    for secret in sorted(secrets, key=len, reverse=True):
        for form in (secret, quote(secret, safe=""), quote_plus(secret)):
            text = text.replace(form, "****")
    masked = _DSN_USERINFO_RE.sub(r"\1\2:****@", text)
    # FILL IN: "://TOKEN@host", Oracle "user/password@", and quoted-key mappings — bounded by AC1 and AC2
    return _DSN_SECRET_PARAM_RE.sub(r"\1\2****", masked)
```
**Why**: Longest first, so that a secret contained in another one does not leave a remainder.

### `querysource/datasources/handlers/datasource.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'attributes = {**dt.to_dict(), **data}' querysource/datasources/handlers/datasource.py)
# in the try around `attributes = {**dt.to_dict(), **data}` (verified: querysource/datasources/handlers/datasource.py:742)
                    except (ValidationError, ValueError) as ex:
                        return self.error(
                            response={"message": "Invalid datasource", "fields": _invalid_fields(ex)},
                            status=406
                        )
# FILL IN: place it so NoDataFound and the driver errors keep their own branches; if ValidationError is a
#          ValueError subclass, the insert path's order (ValueError first) hides the fields: fix that too — AC4
```
**Why**: Same answer as the insert path, never the submitted values.

### `querysource/datasources/handlers/utils.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def test_connection(self, request: web.Request):' querysource/datasources/handlers/utils.py)
# inside `async def test_connection(self, request: web.Request):` (verified: querysource/datasources/handlers/utils.py:92)
        secrets = _secret_values(params)
        # FILL IN: use _mask_text(str(ex), secrets) at every place that returns or logs exception text — AC3, AC5
```
**Why**: The submitted parameters are the only reliable source of the secret's exact text.

### FILL IN checklist
- [ ] Three new shapes — AC1, AC2
- [ ] `_secret_values` — AC3
- [ ] Every returned `str(ex)` — AC5
- [ ] Order of the `except` branches — AC4

---

## Acceptance Criteria

- [ ] AC1 to AC6 of the spec hold.
- [ ] The test bodies assert that the secret string is absent from the whole serialized response.

---

## Validation Commands

- `pytest tests/datasources/test_datasource_redaction.py -q`
- `pytest tests/datasources/test_datasource_view_write_gate.py -q`
- `pytest tests/datasources/test_datasource_view_pbac.py -q`

---

## Test Specification

```python
@pytest.mark.parametrize("text", [
    "https://s3cr3t-token@host/x",
    "scott/s3cr3t-token@//db:1521/orcl",
    "bad options {'password': 's3cr3t-token', 'host': 'h'}",
    "postgres://u:s3cr3t-token@h:5432/d",
])
def test_mask_text_shapes(text: str) -> None:
    masked = _mask_text(text)
    assert "s3cr3t-token" not in masked


@pytest.mark.parametrize("text", ["mail ops@example.com", "postgres://host/db", "/etc/ssl/ca.pem"])
def test_text_without_secrets_is_unchanged(text: str) -> None:
    assert _mask_text(text) == text
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-datasource-fixes --feature-id FEAT-194`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1014 handlers-datasource-fixes verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1014
- Feature: handlers-datasource-fixes
- Implementation SHA: efc947b6474b60d7197b4772d40db8335c58a894
- Closed at (UTC): 2026-12-29T22:29:11+00:00
- Fix commits: efc947b6474b60d7197b4772d40db8335c58a894

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 139s · Tokens: 71420 total |
