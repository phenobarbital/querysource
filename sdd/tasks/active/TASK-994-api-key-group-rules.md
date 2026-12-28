# TASK-994: Validate and preserve API-key groups

**Feature**: FEAT-190 - API-key groups on stored query definitions
**Spec**: `sdd/specs/query-slug-apikey-groups.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–3h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §§2–3 M1. Saving a definition replaces attributes. Separate strict incoming validation from lenient stored reads so editors can preserve grants and malformed data cannot open a slug.

Independent of persistence changes. The public reader calls the app-provided repository through its mapping and can be tested with a double.

---

## Scope

**Ladder**: M1: mark rules · R7 · `TenantError` at `querysource/tenant_errors.py:22` and `json.loads`. Does NOT Exist `api_key_groups` (query: `rg api_key_groups querysource`) · G2, AC1–AC6 · Mark validation, resolution and host entry point · ~130 LOC (module estimate)

- Implement the seven helpers and API_KEY_GROUPS. Register the two stable error statuses.
- Test every authorization and normalization outcome, input immutability and default-store lookup.

**NOT in scope**: SQL, handler or policy changes, checking group membership in a database, and policy generation.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/tenant_errors.py` | MODIFY | Register 400 and 403 |
| `querysource/api_key_groups.py` | CREATE | Pure mark rules and public reader |
| `tests/test_api_key_groups.py` | CREATE | Mark and host adapter tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `e8efb826`. Recheck the named anchors after dependency commits.

### Verified Imports

```python
import json
import logging
from collections.abc import Mapping
from typing import Any

from querysource.tenant_errors import TenantError

# Unit tests, including the module created here
from unittest.mock import AsyncMock, Mock

import pytest

from querysource.api_key_groups import (
    API_KEY_GROUPS, decode_attributes, declares_api_key_groups, get_api_key_slugs,
    parse_api_key_groups, read_api_key_groups, resolve_api_key_groups, strip_api_key_groups,
)
from querysource.tenant_errors import TenantError
```

TenantError is defined at `querysource/tenant_errors.py:22`. The new module must remain independent of handler and repository imports. Use an AsyncMock for the planned `api_key_slugs(store)` method.

### Existing Signatures to Use

- `querysource/tenant_errors.py:5` · `OWNERSHIP_STATUS` — `OWNERSHIP_STATUS = {`
- `querysource/tenant_errors.py:25` · `TenantError.__init__` — `def __init__(self, message: str, *, error_code: str, details: dict | None = None) -> None:`
- `querysource/tenants.py:394` · `TenantRegistry.resolve` — `def resolve(self, tenant: str | None = None) -> QueryStore:`

### Does NOT Exist

- The key is currently unreserved. Its presence in old JSONB does not establish authorization.
- There is no grant table or automatic merge of ordinary attributes.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/tenant_errors.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/api_key_groups.py",
      "action": "CREATE"
    },
    {
      "path": "tests/test_api_key_groups.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/tenant_errors.py#OWNERSHIP_STATUS",
    "sym:querysource/tenant_errors.py#TenantError.__init__",
    "sym:querysource/tenants.py#TenantRegistry.resolve"
  ]
}
```

---

## Implementation Notes

Use a module logger. Raise TenantError with client-safe messages and no details for the two new errors. An explicit null group list requests removal. Null attributes request preservation. Preserve case and use membership checks before defaults can erase intent.

Use the installed environment and run tests from the feature checkout with `PYTHONPATH=.` so imports resolve to that checkout. Keep helpers private and use typed signatures and Google-style docstrings.

---

## Implementation Blueprint

### Steps (in order)

1. Register both statuses first because TenantError indexes the status mapping on construction.
2. Implement the decoder and parser before comparison so a malformed request cannot look like an empty grant.
3. Separate the permissive read and move paths from incoming validation because existing rows can be malformed.
4. Exercise the host adapter with app doubles so the rules can ship before the SQL reader.

### `querysource/tenant_errors.py` (MODIFY)

```python
# occurrences: 1 (grep -Fc "\"move_run_in_flight\": 409," querysource/tenant_errors.py)
# verified: querysource/tenant_errors.py:18 | `    "move_run_in_flight": 409,`
# AFTER the verified entry in OWNERSHIP_STATUS
    "invalid_api_key_groups": 400,
    "api_key_groups_forbidden": 403,
```

**Why**: Both codes must construct successfully before the handler can render them.

### `querysource/api_key_groups.py` (CREATE)

```python
"""Validate stored query grants and read the configured default store."""
import json
import logging
from collections.abc import Mapping
from typing import Any

from querysource.tenant_errors import TenantError

_logger = logging.getLogger(__name__)
API_KEY_GROUPS: str = "api_key_groups"

def decode_attributes(value: Any) -> dict[str, Any] | None:
    """Copy an object, decode object JSON once or accept null. Raise invalid_api_key_groups on invalid input."""
    # FILL IN: Copy mappings and accept SQL null. Decode object text exactly once (AC4).

def parse_api_key_groups(value: Any) -> tuple[str, ...]:
    """Validate and normalise an incoming mark; None and [] give ().

    Raises TenantError(invalid_api_key_groups) when the format is wrong.
    """
    # FILL IN: Validate the raw list before stripping, deduplicating and sorting (AC4).

def read_api_key_groups(attributes: Any) -> tuple[str, ...]:
    """Return the stored mark from an attributes value (mapping or JSON text).

    Lenient: a missing or malformed mark gives () and a malformed one logs a warning.
    """
    # FILL IN: Warn once per malformed stored mark and return an empty tuple (AC6).

def declares_api_key_groups(attributes: Any) -> bool:
    """Return True when an incoming attributes value (mapping or JSON text) has the key, even if empty."""
    # FILL IN: Use key membership, including null and empty values (AC2).

def resolve_api_key_groups(
    stored: Any, incoming: Any, *, authorized: bool, default_store: bool
) -> dict[str, Any] | None:
    """Return the attributes value to write, applying the table in §2.

    Read stored values leniently. Validate incoming values with decode_attributes. Return a fresh mapping
    for an object or a retained mark, including a mark retained over null. Preserve every other incoming
    key. With no mark to keep, null remains null. Never mutate the inputs.
    Raises TenantError: invalid_api_key_groups | api_key_groups_forbidden.
    """
    # FILL IN: Compare normalized sets using the §2 table, checking store eligibility first (AC2–AC5).

def strip_api_key_groups(attributes: Any) -> Any:
    """Remove the mark from a copy. Return decoded objects as mappings ready for the JSONB codec."""
    # FILL IN: Preserve other values, returning a fresh object for JSONB on moves (AC5).

async def get_api_key_slugs(app: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """Return {group: sorted slugs} for the default store of app.

    Uses app["qs_tenant_registry"].resolve(None) and app["qs_definition_repository"].api_key_slugs(store).
    Raises TenantError(tenant_store_unavailable) when either is missing; database errors propagate.
    """
    # FILL IN: Resolve the default and await the repository once. Propagate read failures (AC6).
```

**Why**: The repository imports the rules. Resolving app dependencies at call time avoids an import cycle.

### `tests/test_api_key_groups.py` (CREATE)

```python
"""Cover normalized grant semantics and the host read boundary."""
from unittest.mock import AsyncMock, Mock

import pytest

from querysource.api_key_groups import (
    API_KEY_GROUPS, decode_attributes, declares_api_key_groups, get_api_key_slugs,
    parse_api_key_groups, read_api_key_groups, resolve_api_key_groups, strip_api_key_groups,
)
from querysource.tenant_errors import TenantError

def test_parse_normalises() -> None:
    """Check strips, removes repeats, sorts, None and [] give ()."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_parse_rejects() -> None:
    """Check string, mapping, non-string item, blank item, `*`, 51 items, 256 characters."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_read_is_lenient(caplog: pytest.LogCaptureFixture) -> None:
    """Check JSON text, missing key, malformed mark (warning, empty result)."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_resolve_table() -> None:
    """Check every row of the §2 table, authorised and not."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_resolve_keeps_other_keys() -> None:
    """Check `scheduler` and unknown keys unchanged, inputs not mutated."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_resolve_other_store() -> None:
    """Check a non-empty mark is rejected, an empty one is accepted."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_decode_attributes() -> None:
    """Check copy mappings, decode object JSON once, accept null, reject malformed JSON and other shapes."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

def test_strip_for_jsonb() -> None:
    """Check mapping and object JSON give a fresh mapping without the mark, other keys intact."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.

async def test_get_api_key_slugs_unavailable() -> None:
    """Check missing registry or repository raises."""
    # FILL IN: Exercise the matching §4 case and assert its observable result.
```

**Why**: Use explicit assertions on return types and errors so accidental coercion cannot pass.

### FILL IN checklist

- [ ] Cover AC4 boundaries before deduplication, including 50/51 items and 255/256 stripped characters.
- [ ] Implement all keep/replace/clear cases with independent input copies and verify AC2–AC5.
- [ ] Check the AC6 missing dependencies and successful and failed repository reads.

---

## Acceptance Criteria

- [ ] AC4 — Accept a mapping, object JSON text decoded once or null. Reject malformed or other shapes. A non-null mark must be a list of at most 50 strings, each 1–255 characters after trimming and free of `*`.
- [ ] AC1–AC3 — Omission preserves the mark, normalized equal sets need no permission, changes require authority. Empty lists and null clear only with authority if a mark exists. Strip the key for empty results. A 403 tells the editor to omit api_key_groups or request permission.
- [ ] AC5 — Reject nonempty declarations outside the default store before authorization. Preserve incoming unrelated keys, returning null when input was null and there is no grant to keep.
- [ ] AC6 — Return sorted tuples, warn on malformed stored data, resolve None once and raise tenant_store_unavailable for either missing dependency. Propagate database errors.
- [ ] AC9 — Run `ruff check querysource/tenant_errors.py querysource/api_key_groups.py tests/test_api_key_groups.py` and the validation commands below. Record any skips or expected failures.

---

## Validation Commands

- `pytest tests/test_api_key_groups.py -q`

---

## Test Specification

- `test_parse_normalises` — strips, removes repeats, sorts; None and [] give ()
- `test_parse_rejects` — string, mapping, non-string item, blank item, `*`, 51 items, 256 characters
- `test_read_is_lenient` — JSON text, missing key, malformed mark (warning, empty result)
- `test_resolve_table` — every row of the §2 table, authorised and not
- `test_resolve_keeps_other_keys` — `scheduler` and unknown keys unchanged; inputs not mutated
- `test_resolve_other_store` — a non-empty mark is rejected; an empty one is accepted
- `test_decode_attributes` — copy mappings, decode object JSON once, accept null, reject malformed JSON and other shapes
- `test_strip_for_jsonb` — mapping and object JSON give a fresh mapping without the mark, other keys intact
- `test_get_api_key_slugs_unavailable` — missing registry or repository raises

Include a double-encoded JSON object, same-set reordering, missing key versus explicit null, and a successful empty read versus a raised error. Assert the original mappings and nested values are unchanged.

---

## Agent Instructions

1. Start with `$sdd-start TASK-994` in the main checkout. Work only in the FEAT-190 feature worktree it provisions or reuses.
2. Read the spec, confirm dependencies are done in `sdd/tasks/index/query-slug-apikey-groups.json` and verify the codebase contract. Record the in-progress state through the workflow.
3. Complete the blueprint within the declared files. Resolve all FILL IN items before running validation and committing only scoped changes.
4. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD. Inspect and commit the resulting SDD state.

---

## Completion Note

Pending workflow finalization.
