# TASK-982: OData settings and startup validation

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-981
**Assigned-to**: unassigned

---

## Context

Spec §2 "Settings" and §3 Module 10 (`validate_odata_settings`). The settings are split from the wiring task so that credentials (TASK-988) and the handler (TASK-991) can import them before the routes exist. Host and tenant values are injected by the environment (spec §8, Deployment owner).

---

## Scope

- Add `ODATA_ENABLED`, `ODATA_BASE_URL`, `ODATA_RESOURCE_URI`, `ODATA_AUTHORIZATION_URI`, `ODATA_PAGE_SIZE`, `ODATA_SCHEMA_CACHE_TTL`, `ODATA_NAMESPACE` to `querysource/conf.py`.
- Add `validate_odata_settings() -> None` implementing the startup checks of spec §2.
- Tests in `tests/odata/test_settings.py` (`test_odata_base_urls`).

**NOT in scope**: calling `validate_odata_settings` at startup and registering routes (TASK-992); `docs/env.example` (TASK-993).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/conf.py` | MODIFY | Seven settings and the validator |
| `tests/odata/test_settings.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from urllib.parse import urlsplit            # standard library
from navconfig import config                 # verified: already the config object used throughout querysource/conf.py
```

### Existing Signatures to Use
```python
# querysource/conf.py
QSURL_MAX_RESIDUAL_ROWS = config.getint("QSURL_MAX_RESIDUAL_ROWS", fallback=50000)   # line 417
# config.get(name, fallback=...), config.getint(...), config.getboolean(...) are the accessors used in this file
#   (getboolean: unverified — check before use with: grep -n "getboolean" querysource/conf.py | head -3)
```

### Does NOT Exist
- ~~any `ODATA_*` setting~~ — added here
- ~~`validate_odata_settings`~~ — added here
- ~~a settings class~~ — `conf.py` uses module-level names

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/conf.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/odata/test_settings.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- `ODATA_RESOURCE_URI` defaults to the origin (scheme + host[:port]) of `ODATA_BASE_URL`; an explicit value must equal that origin.
- Validation runs only when `ODATA_ENABLED`; with it false the function returns at once.
- Raise `ValueError` with the setting name and the reason; never include the value of a URL carrying userinfo.
- Normalise one trailing slash of `ODATA_BASE_URL` at import time.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Insert the settings block after the qsurl setting — *why*: it is the neighbouring front-end and the anchor is unique.
2. Add the validator at the end of the same block — *why*: TASK-992 imports it from `querysource.conf`.
3. Write tests that monkeypatch the module attributes — *why*: conf is evaluated at import.

### `querysource/conf.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'QSURL_MAX_RESIDUAL_ROWS = config.getint("QSURL_MAX_RESIDUAL_ROWS", fallback=50000)' querysource/conf.py)
# AFTER — insert below `QSURL_MAX_RESIDUAL_ROWS = config.getint("QSURL_MAX_RESIDUAL_ROWS", fallback=50000)` (verified: querysource/conf.py:417)

## OData v4 endpoint for Power BI (FEAT-188).
ODATA_ENABLED = config.getboolean("ODATA_ENABLED", fallback=False)
ODATA_BASE_URL = (config.get("ODATA_BASE_URL", fallback=None) or "").rstrip("/") or None
ODATA_RESOURCE_URI = config.get("ODATA_RESOURCE_URI", fallback=None)
ODATA_AUTHORIZATION_URI = config.get("ODATA_AUTHORIZATION_URI", fallback=None)
ODATA_PAGE_SIZE = config.getint("ODATA_PAGE_SIZE", fallback=5000)
ODATA_SCHEMA_CACHE_TTL = config.getint("ODATA_SCHEMA_CACHE_TTL", fallback=900)
ODATA_NAMESPACE = config.get("ODATA_NAMESPACE", fallback="QuerySource")


def odata_resource_uri() -> str | None:
    """Origin of ODATA_BASE_URL, or the explicit ODATA_RESOURCE_URI."""
    # FILL IN: urlsplit(ODATA_BASE_URL) -> f"{scheme}://{netloc}" — bounded by spec §2 Settings.
    raise NotImplementedError


def validate_odata_settings() -> None:
    """Check the OData settings at startup.

    Raises:
        ValueError: Naming the setting and the reason.
    """
    if not ODATA_ENABLED:
        return
    # FILL IN: require ODATA_BASE_URL (https, no userinfo, no query, no fragment, non-empty path),
    # require ODATA_AUTHORIZATION_URI (https), an explicit ODATA_RESOURCE_URI must equal the derived
    # origin, ODATA_PAGE_SIZE > 0, ODATA_SCHEMA_CACHE_TTL >= 0 — bounded by spec §2 "With OData enabled".
    raise NotImplementedError
```
**Why**: Module-level names follow the file's convention. Functions read the module globals at call time so tests can monkeypatch them.

### FILL IN checklist
- [ ] `conf.py::odata_resource_uri` — origin derivation
- [ ] `conf.py::validate_odata_settings` — the listed checks
- [ ] `tests/odata/test_settings.py` — cases below

---

## Acceptance Criteria

- [ ] With `ODATA_ENABLED` false nothing is validated.
- [ ] A base URL with userinfo, a query string, a fragment, `http` or no path fails; a valid one passes.
- [ ] The derived resource URI has no path; an inconsistent explicit one fails.
- [ ] A non-positive page size fails.
- [ ] Existing imports of `querysource.conf` are unaffected.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_settings.py -q`

---

## Test Specification

```python
# tests/odata/test_settings.py
import pytest
from querysource import conf

def _set(monkeypatch, **values):
    for name, value in values.items():
        monkeypatch.setattr(conf, name, value)

def test_disabled_skips_validation(monkeypatch):
    _set(monkeypatch, ODATA_ENABLED=False, ODATA_BASE_URL=None)
    conf.validate_odata_settings()

def test_odata_base_urls(monkeypatch):
    _set(monkeypatch, ODATA_ENABLED=True, ODATA_BASE_URL="https://api.example.test/odata",
         ODATA_RESOURCE_URI=None, ODATA_AUTHORIZATION_URI="https://login.microsoftonline.com/t/oauth2/authorize",
         ODATA_PAGE_SIZE=5000, ODATA_SCHEMA_CACHE_TTL=900)
    conf.validate_odata_settings()
    assert conf.odata_resource_uri() == "https://api.example.test"

# also parametrized failures: http scheme, userinfo, query, fragment, empty path, bad resource override, page size 0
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
   `parrot sdd task close TASK-982 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-982
- Feature: querysource-powerbi
- Implementation SHA: 733c47bc5b029c30c14e68b9dcdd6a0cb8cf723a
- Closed at (UTC): 2026-12-29T13:02:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | only the 2 failures and 8 errors of issue:3b86ce370b7e remain; task tier 18 passed |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 68s · Tokens: n/a |
