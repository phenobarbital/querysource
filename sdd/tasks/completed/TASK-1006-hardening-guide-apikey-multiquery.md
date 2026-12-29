# TASK-1006: Hardening guide for keyed MultiQuery

**Feature**: FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC
**Spec**: `sdd/specs/apikeys-scoped-multiquery.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-1001
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 (AC 13). `policies/HARDENING.md` tells operators that stored MultiQuery is outside
what an API key may do. After this feature that is no longer true: a key can run a stored MultiQuery
with explicit grants. Operators need the actions, the mandatory default deny, how to write a grant
and what to do on key rotation. The guide is written in Spanish, like the rest of the file.

---

## Scope

**Ladder**: R6 · reuses the MODIFY row `policies/HARDENING.md:327` of spec §6 Edit Sites · est. 0 LOC (documentation only)

- Replace the paragraph that puts stored MultiQuery out of key scope with the new rules.
- Add the six `slug:multi_*` actions to "Acciones en uso".
- Document everything listed under "Content to write" below.

**NOT in scope**: any other section of the guide; any code, policy or test file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `policies/HARDENING.md` | MODIFY | keyed MultiQuery section and action list |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `7a770724` (dev, 2026-12-29).

### Verified Imports
```python
# none — documentation task
```

### Existing Signatures to Use
```text
policies/HARDENING.md
  :35-37   **Acciones en uso**: `slug:execute`, `slug:list`, `slug:read`, `datasource:use`,
           `datasource:list`, `driver:use`, `driver:list`, `raw_query:execute`, y (FEAT-182)
           `slug:view`, `slug:manage`, `driver:query`.
  :327-332 La clave no crea sesión. QS evalúa `slug:execute`, `datasource:use`,
           `driver:use` y los filtros con la identidad verificada del propietario. Las
           claves requieren PBAC operativo. Las credenciales en `?apikey=`, el Query
           Executor, MultiQuery (incluso guardado), las rutas de otros tenants y el acceso
           directo a drivers quedan fuera de este permiso. Las sesiones y bearer conservan
           sus controles habituales.

policies/apikeys.yaml (TASK-1001)
  policy `apikey_multiquery_default_deny`: effect deny, resources ["slug:*"], the six actions,
  subjects.auth_methods ["apikey"], priority 500, enforcing true; a commented grant example at priority 600

Facts to document (spec §2, §7):
  grantable in Phase 1: slug:multi_execute, slug:multi_source, slug:multi_export, slug:multi_write
  reserved, always refused: slug:multi_raw, slug:multi_remote
  route: GET/POST /api/v1/service/queries/{slug}; v2/v3, inline MultiQuery, the Query Executor and
  other tenants' routes stay closed to keys
  requires navigator-auth >= 1.1.0
```

### Does NOT Exist
- ~~a `wiki/` directory or tech wiki~~ — `techwiki` is `null`; this file is the operator documentation
- ~~per-key scopes stored on the key~~ — Phase 2, not built; do not document it as available
- ~~a grant that works without `enforcing: true` or at priority 500 or lower~~ — it is ignored (spec §7)
- ~~an owner-wide grant (`user_id` without `device_id`)~~ — refused with 403
- ~~English text in this file~~ — the guide is in Spanish; policy names and YAML keys stay in English

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "policies/HARDENING.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Content to write (all required by spec §3 Module 6)
1. The four grantable actions and what each one covers (the table of spec §2, in Spanish).
2. The two reserved actions and why raw SQL and remote children are refused in Phase 1 (spec §7
   "Raw and remote children").
3. The default deny is mandatory: without `policies/apikeys.yaml` loaded, keyed MultiQuery answers 403.
4. The nil UUID `00000000-0000-0000-0000-000000000000` is reserved; a policy that names it as a
   device disables keyed MultiQuery.
5. A grant names the key by `user_id` and `device_id`, lists the exact slug and each action, has
   `enforcing: true` and a priority above 500. One policy per key and pipeline. Include the YAML
   example of `policies/apikeys.yaml`.
6. Rotation: a rotated key gets a new `device_id`; update the grant during the grace period.
7. When a keyed request answers 400, 403 or 404 (spec §2, paragraph after the numbered list).
8. Use a dedicated low-privilege user for report keys: a leaked key still reads every single slug
   its owner can read.
9. Requires navigator-auth 1.1.0 or later.

### Key Constraints
- Spanish prose, same heading levels and table style as the surrounding sections.
- Do not include a real device id, user id or key value; use the placeholders of `policies/apikeys.yaml`.
- Keep the statements that remain true: keys need PBAC, `?apikey=` is refused, the executor,
  inline MultiQuery, other tenants' routes and direct driver access stay closed.

---

## Implementation Blueprint

### Steps (in order)
1. Read `policies/apikeys.yaml` — *why*: the grant example in the guide must match the shipped file
   exactly, so operators can copy either one.
2. Add the six actions to "Acciones en uso" — *why*: that list is where operators look up valid
   action names.
3. Rewrite the paragraph at line 327 and add the new subsection below it — *why*: the old sentence
   says stored MultiQuery is out of scope, which is now wrong.

### `policies/HARDENING.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '\*\*Acciones en uso\*\*' policies/HARDENING.md) -->
<!-- REPLACE the sentence starting `**Acciones en uso**` (verified: policies/HARDENING.md:35-37): keep its text and append -->
, y (FEAT-189, solo claves API) `slug:multi_execute`, `slug:multi_source`, `slug:multi_export`,
`slug:multi_write`, `slug:multi_raw`, `slug:multi_remote`.

<!-- occurrences: 1 (verified: grep -c 'La clave no crea sesión.' policies/HARDENING.md) -->
<!-- REPLACE the paragraph starting `La clave no crea sesión.` (verified: policies/HARDENING.md:327-332) with: -->
La clave no crea sesión. QS evalúa `slug:execute`, `datasource:use`,
`driver:use` y los filtros con la identidad verificada del propietario. Las
claves requieren PBAC operativo. Las credenciales en `?apikey=`, el Query
Executor, MultiQuery en línea, las rutas de otros tenants y el acceso
directo a drivers quedan fuera de este permiso. Un MultiQuery guardado solo
se ejecuta con clave si existe una concesión explícita (ver «MultiQuery
guardado con clave API»). Las sesiones y bearer conservan sus controles
habituales.

### MultiQuery guardado con clave API

<!-- FILL IN: items 1–9 of "Content to write", in that order, in Spanish — bounded by spec §3 Module 6, AC 13 -->
```
**Why**: the first paragraph keeps every statement that is still true and changes only the
MultiQuery clause. The new subsection goes directly below it, before the paragraph that starts
`Cada ejecución HTTP genera un log de invocación`, so the audit description still follows.
Match the heading level of the neighbouring subsections; adjust `###` if they use another level.

### FILL IN checklist
- [ ] `HARDENING.md` subsection "MultiQuery guardado con clave API" — the nine content items; bounded by spec §3 Module 6, AC 13

---

## Acceptance Criteria

- [ ] The guide no longer says stored MultiQuery is outside key scope
- [ ] "Acciones en uso" lists the six actions
- [ ] All nine content items are present, in Spanish (AC 13)
- [ ] The grant example matches `policies/apikeys.yaml`
- [ ] No other section of the file changed

---

## Validation Commands

- `pytest tests/auth/test_service_apikey.py -q`

---

## Test Specification

No new test: documentation only. The validation command is the existing API-key route suite; it
confirms the documented single-slug behaviour is unchanged. Also check by eye that the grant example
equals the one in `policies/apikeys.yaml`.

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
9. **Close the task** with `parrot sdd task close TASK-1006 apikeys-scoped-multiquery verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-1006
- Feature: apikeys-scoped-multiquery
- Implementation SHA: 3110186342e76c044a99984eb6137389c9a0a377
- Closed at (UTC): 2026-12-29T01:29:37+00:00
- Fix commits: b8ec83ce8f82fefbaf95abc01a98582e14c14c14

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 110s · Tokens: n/a |
