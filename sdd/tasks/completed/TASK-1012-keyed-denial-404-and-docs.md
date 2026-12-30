# TASK-1012: Answer 404 for real keyed child denials; document the new rules

**Feature**: FEAT-192 — MultiQuery access parity: source checks, caller identity and per-user database credentials
**Spec**: `sdd/specs/handlers-multi-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-1011
**Assigned-to**: unassigned
**Discovered-from**: `issue:ebb0ccf091b0`
**Discovered-from**: `issue:4eba53b2d741`

---

## Context

Spec M6. The current test fakes the executor. On the real path `UserFilterDenied` answers 403 to a key, against FEAT-189 AC 3.

---

## Scope

- Answer 404 for a keyed run in the `UserFilterDenied` branch; keep 403 for other callers.
- Test both denials through the real `QueryObject` and thread join.
- Update `policies/HARDENING.md` (it is written in Spanish).
- Fix the three ruff I001 findings of `tests/conftest.py`.

**NOT in scope**: changing the exception classes or their codes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/multi.py` | MODIFY | Denial status |
| `tests/auth/test_apikey_multiquery.py` | MODIFY | Real child path |
| `policies/HARDENING.md` | MODIFY | Rules |
| `tests/conftest.py` | MODIFY | Import order |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.exceptions import QueryAccessDenied, UserFilterDenied  # verified: querysource/handlers/multi.py:31
```

### Existing Signatures to Use
```python
# querysource/handlers/multi.py
except UserFilterDenied as err:  # line 903
# querysource/queries/obj.py
except (SemanticError, QueryAccessDenied, UserFilterDenied):  # line 154; re-raised unchanged
```

### Does NOT Exist
- ~~`QueryAccessDenied` raised by `get_provider`~~ — nothing raises it there; the real sources are the semantic layer and row filtering.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/multi.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/auth/test_apikey_multiquery.py",
      "action": "MODIFY"
    },
    {
      "path": "policies/HARDENING.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/conftest.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/multi.py#QueryHandler.query"
  ]
}
```

---

## Implementation Notes

- Fake only the database: patch the connection, not the executor, the thread or `QueryObject`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the real-path tests; the row-filter one must fail with 403 first.
2. Change the branch.
3. Write the documentation.
4. Run `ruff check --fix --select I001 tests/conftest.py` and read the diff — *why*: import order in a conftest can have side effects.

### `querysource/handlers/multi.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'except UserFilterDenied as err:' querysource/handlers/multi.py)
# inside `except UserFilterDenied as err:` (verified: querysource/handlers/multi.py:903)
            if keyed:
                # Every child denial of a keyed run looks the same.
                raise web.HTTPNotFound() from err
```
**Why**: AC12.

### `policies/HARDENING.md` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'driver:use` sobre `driver:db`' policies/HARDENING.md)
# update the paragraph at `driver:use` sobre `driver:db`` (verified: policies/HARDENING.md:394)
# FILL IN (Spanish), bounded by AC14:
#  - driver names: db -> driver:db; datasource -> its driver; otherwise the provider name
#  - MultiQuery children need datasource:use and driver:use for every caller
#  - PG_<USER>_* / PG_<PROFILE>_*: now effective; a named datasource keeps its destination; precedence over
#    QS_MULTIQUERY_USER, so the override user must be read-only; user and profile names share a namespace
```
**Why**: Operators must review their variables and policies before upgrading.

### FILL IN checklist
- [ ] Documentation — AC14

---

## Acceptance Criteria

- [ ] Spec AC12, AC14 and AC15 hold.
- [ ] `test_keyed_child_denial_returns_404` no longer replaces the executor, or a real-path test exists next to it.
- [ ] `ruff check tests/conftest.py` passes.

---

## Validation Commands

- `pytest tests/auth/test_apikey_multiquery.py -q`
- `pytest tests/handlers/test_multiquery_pbac_smoke.py -q`

---

## Test Specification

```python
async def test_keyed_row_filter_denial_is_404() -> None:
    """Real QueryObject, user_filtering definition, claim missing: 404; Transform and Output are skipped."""


async def test_session_row_filter_denial_is_403() -> None: ...
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-multi-tech-debt --feature-id FEAT-192`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1012 handlers-multi-tech-debt verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1012
- Feature: handlers-multi-tech-debt
- Implementation SHA: 814a650f7814d5a67aabee59dea6df34f03757ff
- Closed at (UTC): 2026-12-29T23:30:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 · Duration: 810s · Tokens: n/a |
