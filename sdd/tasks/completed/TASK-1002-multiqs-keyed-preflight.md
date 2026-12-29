# TASK-1002: MultiQS keyed body preflight, sources for the authorizer, child denials

**Feature**: FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC
**Spec**: `sdd/specs/apikeys-scoped-multiquery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-1000
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2. The executor must (1) validate a keyed body against the loaded child aliases
before any owner check, (2) hand the authorizer the normalized `sources` it is about to run, and
(3) let a child's `QueryAccessDenied` reach the handler as itself when the run is keyed. All three
are opt-in through a new optional constructor argument; callers that do not pass it behave as today.

The `authorize` callback gains a fourth argument. Its only caller-side implementation is
`QueryHandler._authorize_pipeline`, so this task also widens that signature and the one test that
calls it positionally. Without that, the stored MultiQuery route would fail between this task and
TASK-1003. The spec lists those two edits under Module 3; they are done here only to keep the tree
working after each task.

---

## Scope

**Ladder**: R6 · reuses the existing `MultiQS.query` preflight and thread exception handling (spec §6 Edit Sites) · est. 20 LOC

- Add `keyed_body_validator` to `MultiQS.__init__`; change the `authorize` annotation to four arguments.
- In `MultiQS.query`: with a validator set, run validator → `authorize` → deferred parent principal
  check → `_preflight_principal`. Without it, keep today's order. Always pass `sources` to `authorize`.
- With a validator set, a single-query slug wrapped as one child keeps the keyed conditions in the
  per-child mapping.
- With a validator set, re-raise a child's `QueryAccessDenied` before the generic wrapping branch.
- Add the `sources` parameter to `QueryHandler._authorize_pipeline` (accepted, not used yet).
- Update the positional call in `tests/handlers/test_multiquery_stored_preflight.py`; add unit tests
  to `tests/multi/test_multiqs_principal.py`.

**NOT in scope**: writing the validator itself, passing it from the handler, `_authorize_key`
(TASK-1003, TASK-1004); any change to behaviour when `keyed_body_validator` is `None`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/multi/__init__.py` | MODIFY | constructor argument, keyed preflight order, denial propagation |
| `querysource/handlers/multi.py` | MODIFY | `_authorize_pipeline` accepts `sources` |
| `tests/handlers/test_multiquery_stored_preflight.py` | MODIFY | positional call gets the new argument |
| `tests/multi/test_multiqs_principal.py` | MODIFY | tests for order, sources and denial propagation |

---

## Codebase Contract (Anti-Hallucination)

> Test layout: QuerySource is a single package; tests live in `tests/` at the repo root. The
> `packages/<dist>/tests/` rule in `AGENTS.md` describes another repository and does not apply here.

> Verified against `7a770724` (dev, 2026-12-29). TASK-1000 inserts ~40 lines above line 164 of
> `querysource/queries/multi/__init__.py`, so every line number below it will have moved: locate
> each edit by its anchor text, not by its number.

### Verified Imports
```python
from collections.abc import Awaitable, Callable, Mapping   # verified: querysource/queries/multi/__init__.py:4 (already imported)
from ...exceptions import QueryAccessDenied                 # verified: querysource/queries/multi/__init__.py:13-22 (already imported)
from querysource.exceptions import QueryAccessDenied        # verified: querysource/exceptions.py:61 (QueryException subclass, code 404)
import querysource.auth.enforcement as enforcement          # verified: tests/multi/test_multiqs_principal.py:6
from querysource.auth.principal import QSPrincipal          # verified: tests/multi/test_multiqs_principal.py:7
from querysource.queries.multi import MultiQS               # verified: tests/multi/test_multiqs_principal.py:9
```

### Existing Signatures to Use
```python
# querysource/queries/multi/__init__.py
class MultiQS(BaseQuery):                                                      # line 249
    def __init__(self, slug=None, queries=None, files=None, query=None, conditions=None, request=None,
                 loop=None, user_session=None, *, tenant=None, definition=None, principal=None,
                 identity_context=None,
                 authorize: "Callable[[dict, dict, dict], Awaitable[None]] | None" = None, **kwargs)  # authorize at 270
    #   317  self._authorize = authorize
    async def _preflight_principal(self) -> None:                              # line 455; no-op without principal
    async def query(self):                                                     # line 508
        # 535-541  if self._principal is not None: ... await enforce_principal(self._principal, ResourceType.SLUG,
        #              self.slug, "slug:execute", tenant=self._tenant_selector, logger=self._logger)
        # 579-591  multi definition: self._options / _queries / _files / _sources replaced from the stored payload
        # 592-609  single-query slug: slug_conditions = dict(self._conditions);
        #          _reject_reserved_conditions(self.slug, slug_conditions)                      (600)
        #          self._queries = {self.slug: {"slug": self.slug, **slug_conditions}}          (601-603)
        #          self._conditions.clear(); self._options = {}; self._files = {}; self._sources = []
        # 611  await self._preflight_principal()
        # 612  if self._authorize is not None:
        # 614      await self._authorize(self._queries or {}, self._files or {}, self._options or {})
        # 705  conditions = self._conditions.pop(name, {})      <- per-child conditions are read here, by alias
        # 892-898  if isinstance(t.exc, UserFilterDenied): raise UserFilterDenied(...) from t.exc
        # 899  if isinstance(t.exc, (QueryException, DriverError)):
        # 900      raise self.Error(f"Query Error: {t.exc!s}", exception=t.exc)
        # 910  except (QueryException, DriverError): raise     <- a QueryAccessDenied raised inside propagates

# querysource/handlers/multi.py
class QueryHandler(AbstractHandler):                                           # line 46
    async def _authorize_pipeline(
        self, request: web.Request, queries: dict, files: dict, options: dict   # lines 223-224
    ) -> None:
    #   581  authorize=functools.partial(self._authorize_pipeline, request) if slug else None,

# tests/handlers/test_multiquery_stored_preflight.py:175
#   await handler._authorize_pipeline(request, {"b": {"slug": "secret"}, **_RAW}, {"f": {}}, {})
```

### Does NOT Exist
- ~~`MultiQS._keyed_body_validator`~~, ~~`keyed_body_validator`~~ — this task adds them
- ~~another implementation or caller of the `authorize` callback~~ — only `QueryHandler._authorize_pipeline`
  via `functools.partial` (`grep -rn "authorize=" querysource tests` shows that single site)
- ~~`MultiQS(request=…, principal=…)`~~ — raises `ValueError` (`querysource/interfaces/queries.py:125`)
- ~~`QueryHandler._authorize_key`~~ — TASK-1003
- ~~a body validator inside `MultiQS`~~ — the handler supplies it; `MultiQS` only calls it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/queries/multi/__init__.py", "action": "MODIFY"},
    {"path": "querysource/handlers/multi.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_multiquery_stored_preflight.py", "action": "MODIFY"},
    {"path": "tests/multi/test_multiqs_principal.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/queries/multi/__init__.py#MultiQS.__init__",
    "sym:querysource/queries/multi/__init__.py#MultiQS.query",
    "sym:querysource/queries/multi/__init__.py#MultiQS._preflight_principal",
    "sym:querysource/handlers/multi.py#QueryHandler._authorize_pipeline"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- With `keyed_body_validator=None` the method must behave exactly as before, except that
  `authorize` receives `sources` as its third argument. The existing tests in
  `tests/multi/test_multiqs_principal.py` (parent check before `get_slug`) must pass unchanged.
- The validator is synchronous and raises to refuse; `MultiQS` does not catch what it raises.
- Do not log or echo conditions.

### References in Codebase
- `tests/multi/test_multiqs_principal.py:45-57` — how the existing tests stub `get_slug` and stop `query()`
- `querysource/queries/multi/__init__.py:876-898` — the `TenantError` / `UserFilterDenied` re-raise pattern to follow

---

## Implementation Blueprint

### Steps (in order)
1. Change the constructor and store the validator — *why*: everything else keys off
   `self._keyed_body_validator`.
2. Guard the early parent principal check so it is skipped when a validator is set — *why*: the
   spec requires an invalid keyed body to answer 400 before any owner denial (AC 7); the check is
   moved, not removed (step 4).
3. In the single-query-slug branch, keep keyed conditions out of the child entry — *why*: spec §3
   Module 2 forbids merging the whole body into the fallback definition for the keyed path.
4. Replace the preflight block with the two orders — *why*: keyed runs need validator → authorizer
   → owner checks so an unsupported child answers 403 regardless of the owner's permissions.
5. Add the keyed `QueryAccessDenied` re-raise above the generic branch — *why*: `self.Error` turns it
   into a plain `QueryException` with code 500 and the handler could no longer answer 404 (AC 3).
6. Widen `_authorize_pipeline` and fix the positional test call — *why*: `MultiQS` now calls the
   callback with four arguments.
7. Add the tests.

### `querysource/queries/multi/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'authorize: "Callable\[\[dict, dict, dict\], Awaitable\[None\]\] | None" = None,' querysource/queries/multi/__init__.py)
# REPLACE that line (verified: querysource/queries/multi/__init__.py:270) with:
            keyed_body_validator: "Callable[[Mapping[str, Any]], None] | None" = None,
            authorize: "Callable[[dict, dict, list, dict], Awaitable[None]] | None" = None,

# occurrences: 1 (verified: grep -c 'self._authorize = authorize' querysource/queries/multi/__init__.py)
# AFTER — insert below `self._authorize = authorize` (verified: querysource/queries/multi/__init__.py:317)
        # Keyed HTTP runs only: called with the loaded child mapping before any owner check.
        self._keyed_body_validator = keyed_body_validator

# occurrences: 1 (verified: grep -c '            if self._principal is not None:' querysource/queries/multi/__init__.py)
# REPLACE `            if self._principal is not None:` (verified: querysource/queries/multi/__init__.py:535) with:
            if self._principal is not None and self._keyed_body_validator is None:

# occurrences: 1 (verified: grep -c '_reject_reserved_conditions(self.slug, slug_conditions)' querysource/queries/multi/__init__.py)
# The single-query-slug branch around that line (verified: querysource/queries/multi/__init__.py:592-609):
# FILL IN: when self._keyed_body_validator is not None, set self._queries = {self.slug: {"slug": self.slug}}
#          and leave self._conditions untouched (the dispatch loop reads self._conditions.pop(alias));
#          otherwise keep the existing lines exactly — bounded by spec §3 Module 2, third bullet

# occurrences: 1 (verified: grep -c 'await self._authorize(self._queries or {}, self._files or {}, self._options or {})' querysource/queries/multi/__init__.py)
# REPLACE the block from `await self._preflight_principal()` (611) through that line (614) with:
        if self._keyed_body_validator is not None:
            # Keyed order: body, then key decision, then the owner ceiling.
            self._keyed_body_validator(self._queries or {})
            if self._authorize is not None:
                await self._authorize(
                    self._queries or {}, self._files or {}, self._sources or [], self._options or {}
                )
            # FILL IN: the parent principal check skipped at line 535 — when self.slug and
            #          self._principal are set, await enforce_principal(...) with the same arguments
            #          as lines 536-541 — bounded by spec §2 step 5 (owner ceiling)
            await self._preflight_principal()
        else:
            await self._preflight_principal()
            if self._authorize is not None:
                # Same objects that run below: nothing is re-read between check and use.
                await self._authorize(
                    self._queries or {}, self._files or {}, self._sources or [], self._options or {}
                )

# occurrences: 1 (verified: grep -c 'if isinstance(t.exc, (QueryException, DriverError)):' querysource/queries/multi/__init__.py)
# BEFORE — insert above `if isinstance(t.exc, (QueryException, DriverError)):` (verified: querysource/queries/multi/__init__.py:899)
                        if self._keyed_body_validator is not None and isinstance(t.exc, QueryAccessDenied):
                            # Keyed runs keep the type so the handler answers 404.
                            raise QueryAccessDenied() from t.exc
```
**Why this shape**: the constructor signature is the spec's Interface Skeleton. The `else` branch is
today's code with one more argument, so non-keyed callers keep their order. The re-raise creates a
fresh `QueryAccessDenied()` with the generic message so no child detail leaves the executor.

### `querysource/handlers/multi.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'self, request: web.Request, queries: dict, files: dict, options: dict' querysource/handlers/multi.py)
# REPLACE that line (verified: querysource/handlers/multi.py:224) with:
        self, request: web.Request, queries: dict, files: dict, sources: list, options: dict
# and add to the docstring's Args, between ``files`` and ``options``:
#            sources: The normalized ``sources`` list of the pipeline.
```
**Why**: the body is unchanged; `sources` is used by TASK-1003/1004. Accepting it now keeps the
stored MultiQuery route working after this task.

### `tests/handlers/test_multiquery_stored_preflight.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'await handler._authorize_pipeline(request, {"b": {"slug": "secret"}, \*\*_RAW}, {"f": {}}, {})' tests/handlers/test_multiquery_stored_preflight.py)
# REPLACE that line (verified: tests/handlers/test_multiquery_stored_preflight.py:175) with:
    await handler._authorize_pipeline(request, {"b": {"slug": "secret"}, **_RAW}, {"f": {}}, [], {})
```

### `tests/multi/test_multiqs_principal.py` (MODIFY)
```python
# Append at the end of the file (no anchor needed):
# FILL IN: test_keyed_validator_runs_before_owner_checks — MultiQS(slug=..., principal=principal,
#          keyed_body_validator=<raises ValueError>) with get_slug stubbed to a multi payload and the
#          `deny` fixture: query() raises the validator's ValueError and enforce_principal is NOT awaited (AC 7)
# FILL IN: test_keyed_order_is_validator_authorize_owner — record the call order of the validator, an
#          AsyncMock authorize and the `allow` fixture; authorize receives (queries, files, sources, options)
#          with sources a list (spec §3 Module 2)
# FILL IN: test_authorize_receives_sources_without_validator — no validator: owner preflight still runs
#          first and authorize gets four arguments (AC 10)
# FILL IN: test_keyed_single_slug_keeps_conditions_per_child — get_slug returns a non-multi runtime; with a
#          validator the validator is called with {slug: {"slug": slug}} and self._conditions is not cleared
```
**Why**: these four tests pin the two orders and the wrapped-slug rule. The child-denial re-raise is
covered end to end by TASK-1004 (`test_keyed_child_denial_returns_404`), which needs the real join path.

### FILL IN checklist
- [ ] `__init__.py` single-query-slug branch — keyed conditions stay per child; bounded by spec §3 Module 2
- [ ] `__init__.py` deferred parent principal check — same arguments as lines 536-541; bounded by spec §2 step 5
- [ ] `test_multiqs_principal.py` four tests — bounded by AC 7, AC 10 and spec §3 Module 2

---

## Acceptance Criteria

- [ ] `MultiQS(keyed_body_validator=...)` is accepted and stored; the `authorize` annotation has four arguments
- [ ] With a validator: validator → authorize → parent principal check → `_preflight_principal`
- [ ] Without a validator: order unchanged; `authorize` receives `(queries, files, sources, options)`
- [ ] With a validator, a child `QueryAccessDenied` propagates as `QueryAccessDenied`
- [ ] All existing tests in the three test files below pass unchanged apart from the one edited call
- [ ] `ruff check` passes on the four files

---

## Validation Commands

- `pytest tests/multi/test_multiqs_principal.py -q`
- `pytest tests/handlers/test_multiquery_stored_preflight.py -q`
- `pytest tests/handlers/test_multiquery_pbac_smoke.py -q`

---

## Test Specification

See the `tests/multi/test_multiqs_principal.py` block above; follow the existing fixtures
(`principal`, `allow`, `deny`) of that file.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug apikeys-scoped-multiquery --feature-id FEAT-189`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/apikeys-scoped-multiquery.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - Earlier tasks of this feature move line numbers: locate every edit by its anchor text
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/apikeys-scoped-multiquery.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `FILL IN` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-1002 apikeys-scoped-multiquery verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-1002
- Feature: apikeys-scoped-multiquery
- Implementation SHA: f57f1b50f19c47fb8fb1f6854fd3405a9dc90790
- Closed at (UTC): 2026-12-29T01:33:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 · Duration: n/a · Tokens: n/a |
