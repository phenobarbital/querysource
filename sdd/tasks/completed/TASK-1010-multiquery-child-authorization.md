# TASK-1010: Check sources for every MultiQuery child and tighten grants

**Feature**: FEAT-192 — MultiQuery access parity: source checks, caller identity and per-user database credentials
**Spec**: `sdd/specs/handlers-multi-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-1009
**Assigned-to**: unassigned
**Discovered-from**: `issue:19805cc60f72`
**Discovered-from**: `issue:ba2123d007f5`
**Discovered-from**: `issue:4eba53b2d741`

---

## Context

Spec M4. Only keyed MultiQuery checks the children's datasource and driver. Session and bearer runs check neither.

---

## Scope

- Pass `authorize_children` for every HTTP caller and implement it with `_enforce_sources`.
- Cover raw children: `datasource` gives both checks, `driver` gives `driver:use`.
- Refuse a keyed grant that lists any wildcard slug pattern.
- Move `_has_raw_child` to `querysource/queries/multi/__init__.py` and use it there too.

**NOT in scope**: passing identity to children (TASK-1011).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/multi.py` | MODIFY | Authorization |
| `querysource/queries/multi/__init__.py` | MODIFY | Callback and helper |
| `tests/handlers/test_multiquery_pbac_smoke.py` | MODIFY | Session children |
| `tests/auth/test_apikey_multiquery.py` | MODIFY | Grant and keyed children |
| `tests/handlers/test_multiquery_stored_preflight.py` | MODIFY | Source grants for dispatched pipelines |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.queries.multi import MultiQS, _declares_hooks, _output_step_names  # verified: querysource/handlers/multi.py:35
```

### Existing Signatures to Use
```python
# querysource/handlers/multi.py
def _has_raw_child(queries: object) -> bool:  # line 49
async def _authorize_children(self, request, definitions: Mapping[str, Any]) -> None:  # line 387
# querysource/queries/multi/__init__.py
await self._authorize_children(child_definitions)  # line 852
# querysource/handlers/abstract.py (from TASK-1009)
async def _enforce_sources(self, request, datasources, drivers=()) -> None:
```

### Does NOT Exist
- ~~a second policy engine call for children~~ — use `_enforce_sources`.
- ~~definitions for raw children~~ — they have none; read their configuration.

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
      "path": "querysource/queries/multi/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_multiquery_pbac_smoke.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/auth/test_apikey_multiquery.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_multiquery_stored_preflight.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/multi.py#QueryHandler._authorize_children",
    "sym:querysource/handlers/multi.py#QueryHandler._authorize_key",
    "sym:querysource/handlers/multi.py#QueryHandler.query",
    "sym:querysource/queries/multi/__init__.py#MultiQS"
  ]
}
```

---

## Implementation Notes

- **Raw child with neither `datasource` nor `driver`**: it runs on the `pg` default of
  `querysource/queries/models.py#Query.driver`, so `driver:use` on `pg` MUST be checked (AC7). Add a test.
- `tests/handlers/test_multiquery_stored_preflight.py::test_granted_pipeline_is_dispatched` and
  `::test_inline_raw_child_requires_raw_query` expect session callers to dispatch without source grants.
  AC7 now requires them: add `datasource:use` / `driver:use` grants to that file's `_POLICY` for the groups
  that must dispatch. Do not weaken the denial tests in the same file and do not change production code to
  make the old expectations pass.
- The attribute comments in `MultiQS.__init__` say 'Keyed HTTP runs only' for `authorize_children`: update them.

---

## Implementation Blueprint

### Steps (in order)
1. Move `_has_raw_child` first — *why*: a pure move, checked by the existing tests.
2. Extend the callback and wire it for every caller.
3. Tighten `_authorize_key`.

### `querysource/handlers/multi.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def _authorize_children(' querysource/handlers/multi.py)
# replace the method at `async def _authorize_children(` (verified: querysource/handlers/multi.py:387)
    async def _authorize_children(
        self, request: web.Request, definitions: Mapping[str, Any], queries: Mapping[str, Any]
    ) -> None:
        """Apply the single-query route's datasource and driver checks to every child.

        Args:
            request: The current request, so that key-specific policies apply.
            definitions: The loaded definitions of the stored children, by alias.
            queries: The configuration of all children; raw ones have no definition.

        Raises:
            web.HTTPNotFound: When a datasource or a driver is denied.
        """
        datasources = {getattr(d.runtime, "provider", None) or "db" for d in definitions.values()}
        drivers: set[str] = set()
        # FILL IN: for entries without a slug add cfg["datasource"] to datasources, or cfg["driver"] to drivers — AC7
        await self._enforce_sources(request, datasources, drivers)

# query(): authorize_children=functools.partial(self._authorize_children, request) without the `if keyed`

# _authorize_key(): next to `slug_pattern in {...}`
#   and not any("*" in str(p.pattern) or "?" in str(p.pattern)
#               for p in grant._resource_patterns if p.resource_type == ResourceType.SLUG)
```
**Why**: AC7 and AC8. A child must not reach a source that the caller could not use directly.

### `querysource/queries/multi/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'await self._authorize_children(child_definitions)' querysource/queries/multi/__init__.py)
# replace `await self._authorize_children(child_definitions)` (verified: querysource/queries/multi/__init__.py:852)
            await self._authorize_children(child_definitions, self._queries or {})
```
**Why**: Raw children are only described by their configuration.

### FILL IN checklist
- [ ] Raw children — AC7

---

## Acceptance Criteria

- [ ] Spec AC7 and AC8 hold.
- [ ] A denied child stops the run before any thread starts, for session, bearer and keyed callers.
- [ ] `_has_raw_child` is defined once.

---

## Validation Commands

- `pytest tests/handlers/test_multiquery_pbac_smoke.py -q`
- `pytest tests/handlers/test_multiquery_stored_preflight.py -q`
- `pytest tests/auth/test_apikey_multiquery.py -q`
- `pytest tests/multi/test_multiqs_principal.py -q`

---

## Test Specification

```python
async def test_session_children_need_source_use() -> None:
    """Stored and raw children: a denied datasource or driver answers 404; no ThreadQuery starts."""


async def test_grant_with_extra_wildcard_is_refused() -> None:
    """resources [slug:report, slug:*] answers 403."""
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-multi-tech-debt --feature-id FEAT-192`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1010 handlers-multi-tech-debt verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1010
- Feature: handlers-multi-tech-debt
- Implementation SHA: c290e5222b6b4b202f3fba997df461f499b98fcc
- Closed at (UTC): 2026-12-29T23:04:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 3 · Duration: 909s · Tokens: n/a |
