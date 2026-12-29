# TASK-1005: Audit fields for keyed MultiQuery runs

**Feature**: FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC
**Spec**: `sdd/specs/apikeys-scoped-multiquery.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-1004
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (G7, AC 12). Each keyed MultiQuery run must leave an audit record of which
capabilities were used and which key (by device id) used them. The key value itself must never
reach the audit event. `_authorize_key` (TASK-1003) stores the checked capabilities in
`request["qs_capabilities"]`; navigator-auth stores the key identity in
`request[AUTH_API_KEY_IDENTITY_KEY]`. This task copies both into the usage event.

---

## Scope

**Ladder**: R6 · reuses the MODIFY row `querysource/queries/query_log.py:82` of spec §6 Edit Sites · est. 8 LOC

- In `_finish`, add `querysource.capabilities` and `querysource.api_key.device` to `fields`, only
  when the request carries well-formed values.
- Add `test_usage_event_has_capabilities_and_device` to `tests/auth/test_apikey_multiquery.py`.

**NOT in scope**: any change to `query_middleware`, `_write_usage` or the metric labels; reading the
`X-API-KEY` header anywhere in this file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/query_log.py` | MODIFY | two audit fields in `_finish` |
| `tests/auth/test_apikey_multiquery.py` | MODIFY | audit test for keyed and session runs |

---

## Codebase Contract (Anti-Hallucination)

> Test layout: QuerySource is a single package; tests live in `tests/` at the repo root. The
> `packages/<dist>/tests/` rule in `AGENTS.md` describes another repository and does not apply here.

> Verified against `7a770724` (dev, 2026-12-29).

### Verified Imports
```python
from navigator_auth.conf import AUTH_API_KEY_IDENTITY_KEY   # [1.1.0 wheel] navigator_auth/conf.py:127 = "api_key_identity"; ImportError on 1.0.0
from ..auth.user_filter import session_userinfo             # verified: querysource/queries/query_log.py:16 (existing import; add the new one above it)
```

### Existing Signatures to Use
```python
# querysource/queries/query_log.py
def _identifier(value: object) -> str:        # line 25; returns value when it matches [a-zA-Z0-9_.-]{1,128}, else "-"
async def _finish(request: web.Request, operation: str, slug: str, status: int, elapsed: float) -> None:   # line 58
    #   72  fields: dict[str, str | int] = {"event.name": "querysource.query.usage", ...}
    #   79  tenant = _identifier(request.get("qs_tenant"))
    #   80  if tenant != "-": fields["querysource.tenant"] = tenant
    #   82  actor = session_userinfo(request.get("user_session")).get("user_id")
    #   83  if isinstance(actor, (int, str)) and re.fullmatch(r"[0-9]{1,19}", str(actor)):
    #   84      fields["user.id"] = str(actor)
    #   85  message = " ".join(f"{key}={value}" for key, value in fields.items())

# Set by earlier tasks / navigator-auth:
#   request["qs_capabilities"]            frozenset[str] of "slug:multi_*" names (TASK-1003, set only after all checks pass)
#   request[AUTH_API_KEY_IDENTITY_KEY]    (int owner, str device) — device is a lower-case UUID string (36 chars,
#                                         hex and "-"), so it passes _identifier

# tests/auth/test_service_apikey.py:101-103 — how the audit record is read in tests:
#   record, status, actor = service.audit.await_args.args;  "querysource.slug=report" in record.response
```

### Does NOT Exist
- ~~`querysource.capabilities` / `querysource.api_key.device` fields~~ — this task adds them
- ~~a helper that formats capabilities~~ — join inline; add no function
- ~~any read of the `X-API-KEY` header in `_finish`~~ — it must stay that way (AC 12)
- ~~`request["qs_capabilities"]` on session requests or on refused keyed requests~~ — absent, so the field is absent

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/queries/query_log.py", "action": "MODIFY"},
    {"path": "tests/auth/test_apikey_multiquery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/queries/query_log.py#_finish",
    "sym:querysource/queries/query_log.py#_identifier"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Both fields are written only when present and well-formed; a malformed value is skipped silently,
  never logged and never raises (telemetry must not change the response).
- The capability value is the sorted action suffixes joined by `,` — `multi_execute,multi_source` —
  not the full `slug:multi_*` names (spec §2 Data Models).
- The device goes through `_identifier`, like slug and tenant.

---

## Implementation Blueprint

### Steps (in order)
1. Add the import — *why*: the request key is a navigator-auth constant; do not hard-code the string.
2. Insert the two blocks below the `user.id` assignment — *why*: `message` is built from `fields`
   on the next line, so the fields must be added before it.
3. Add the test.

### `querysource/queries/query_log.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from ..auth.user_filter import session_userinfo' querysource/queries/query_log.py)
# BEFORE — insert above `from ..auth.user_filter import session_userinfo` (verified: querysource/queries/query_log.py:16),
# in the third-party import group next to `from opentelemetry import metrics` (line 14):
from navigator_auth.conf import AUTH_API_KEY_IDENTITY_KEY

# occurrences: 1 (verified: grep -c 'fields\["user.id"\] = str(actor)' querysource/queries/query_log.py)
# AFTER — insert below `        fields["user.id"] = str(actor)` (verified: querysource/queries/query_log.py:84),
# at the indentation of the `actor = ...` line (4 spaces):
    capabilities = request.get("qs_capabilities")
    if isinstance(capabilities, (frozenset, set)) and capabilities:
        # FILL IN: fields["querysource.capabilities"] = sorted suffixes (text after "slug:") joined by ","
        #          — only str members; bounded by spec §2 Data Models
        pass
    identity = request.get(AUTH_API_KEY_IDENTITY_KEY)
    if isinstance(identity, tuple) and len(identity) == 2:
        device = _identifier(identity[1])
        if device != "-":
            fields["querysource.api_key.device"] = device
```
**Why this shape**: the anchor `actor = session_userinfo(...)` of spec §6 Edit Sites is at line 82;
the insertion point is two lines lower so the `if` that belongs to `actor` is not split. Replace the
`pass` when completing the `FILL IN`.

### `tests/auth/test_apikey_multiquery.py` (MODIFY)
```python
# Append at the end of the file (reuse the `keyed` fixture of TASK-1004):
# FILL IN: test_usage_event_has_capabilities_and_device — a granted keyed run: record.response contains
#          "querysource.capabilities=multi_execute" and f"querysource.api_key.device={_DEVICE}"; the X-API-KEY
#          header value appears nowhere in record.response; a session run of the same slug has neither
#          field — bounded by AC 12
```

### FILL IN checklist
- [ ] `query_log.py::_finish` capabilities value — sorted suffixes joined by `,`; bounded by spec §2 Data Models
- [ ] `test_apikey_multiquery.py::test_usage_event_has_capabilities_and_device` — bounded by AC 12

---

## Acceptance Criteria

- [ ] A keyed MultiQuery run's usage event carries both fields (AC 12)
- [ ] A session run and a refused keyed run carry neither `querysource.capabilities`
- [ ] The key value appears nowhere in the audit record
- [ ] `tests/auth/test_service_apikey.py` passes untouched
- [ ] `ruff check querysource/queries/query_log.py tests/auth/test_apikey_multiquery.py` passes

---

## Validation Commands

- `pytest tests/auth/test_apikey_multiquery.py -q`
- `pytest tests/auth/test_service_apikey.py -q`

---

## Test Specification

See the test block above.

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
9. **Close the task** with `parrot sdd task close TASK-1005 apikeys-scoped-multiquery verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-1005
- Feature: apikeys-scoped-multiquery
- Implementation SHA: ee2c8b7a9cd98571fe871f6763fa6291f3babdf0
- Closed at (UTC): 2026-12-29T02:48:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 151s · Tokens: n/a |
