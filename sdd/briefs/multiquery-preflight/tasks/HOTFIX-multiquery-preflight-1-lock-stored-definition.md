# HOTFIX-multiquery-preflight-1: Lock the stored definition against request input

**Brief**: `sdd/briefs/multiquery-preflight.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: claude-code

---

## Context

Request conditions are merged into child entries, so a body can change which query runs, in which tenant and on which
host (P2–P5 in the brief).

## Scope

- Add `RESERVED_CONDITION_KEYS` and one helper that rejects them, hooks included.
- Use it at both merge points in `MultiQS.query`, replacing the two hook-only checks. Keep the text
  "request conditions" in the error: an existing test matches it.
- In the plain-slug branch, reset `_files` and `_sources`. A slug request never takes them from the body.
- Write the tests.

**NOT in scope**: PBAC checks (HOTFIX-multiquery-preflight-2); inline pipelines, whose own entries may set `remote` and `worker`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/multi/__init__.py` | MODIFY | Reserved keys, both merge points, reset files and sources |
| `tests/test_multiqs_reserved_conditions.py` | CREATE | Unit tests |

## Codebase Contract (Anti-Hallucination)

```python
# querysource/queries/multi/__init__.py (origin/main 2abc0a23)
from ...interfaces.source_hooks import HOOK_KEYS        # already imported; ("pre-hook", "post-hook")
_HOOKS_LOCATION_ERROR = ...                             # line 65
def _declares_hooks(cfg: object) -> bool                # line 68
if _declares_hooks(slug_conditions):                    # line 573, plain-slug branch
self._queries = {self.slug: {"slug": self.slug, **slug_conditions}}   # line 577
if _declares_hooks(conditions):                         # line 678, per-child merge
query = {**conditions, **query}                         # line 685
```

- `conditions` at line 678 is `self._conditions.pop(name, {})` and may not be a dict; keep tolerating that.
- `_declares_hooks` is also used for files, sources and the write gate. Do not change it.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/queries/multi/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_multiqs_reserved_conditions.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/queries/multi/__init__.py#MultiQS.query",
    "sym:querysource/queries/multi/__init__.py#_declares_hooks"
  ]
}
```

## Implementation Blueprint

Insert after `_declares_hooks`:

```python
#: Keys that decide which query runs, where and as whom. Only the pipeline entry may set them.
RESERVED_CONDITION_KEYS: frozenset[str] = frozenset(
    {"slug", "tenant", "query", "driver", "datasource", "remote", "worker", *HOOK_KEYS}
)


def _reject_reserved_conditions(name: str, conditions: object) -> None:
    """Refuse request conditions that would redefine a stored entry.

    Args:
        name: The entry alias, for the error message.
        conditions: The request conditions for that entry; non-dict values are ignored.

    Raises:
        DriverError: When any reserved key is present.
    """
    if not isinstance(conditions, dict):
        return
    reserved = sorted(RESERVED_CONDITION_KEYS & conditions.keys())
    if reserved:
        raise DriverError(f"{name}: {', '.join(reserved)} cannot be passed as request conditions")
```

At line 573 call `_reject_reserved_conditions(self.slug, slug_conditions)`; at line 678 call it with `name` and
`conditions`. Next to `self._options = {}` (line 582) add `self._files = {}` and `self._sources = []`.

## Acceptance Criteria

- [x] Every reserved key is rejected in both merge points, and no `ThreadQuery` is created.
- [x] Ordinary conditions still reach the child.
- [x] A plain slug with `files` and `sources` in the body runs only the slug.
- [x] A stored child that defines `remote` and `worker` still runs remotely.
- [x] The tests fail without the change.
- [x] `ruff check querysource/queries/multi/__init__.py tests/test_multiqs_reserved_conditions.py` is clean.

## Validation Commands

- `pytest tests/test_multiqs_reserved_conditions.py -q`
- `pytest tests/test_multiqs_source_hooks.py -q`
- `pytest tests/test_multiqs_remote_dispatch.py -q`

## Test Specification

Follow `tests/test_multiqs_source_hooks.py` (`captured` and `_repo` helpers). Parametrise over
`RESERVED_CONDITION_KEYS` for: a plain slug, a stored slug child and a stored raw child.

## Completion Note

Reserved keys are rejected at both merge points, and a plain slug ignores `files` and `sources` from the body. 30 new tests; 22 fail against the previous code (hook keys were already rejected). Related suites pass and ruff is clean on both files.
