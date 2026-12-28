# TASK-995: Ship grant policies and document safe activation

**Feature**: FEAT-190 - API-key groups on stored query definitions
**Spec**: `sdd/specs/query-slug-apikey-groups.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–3h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 M4 and §4 upgrade rehearsal. The baseline admits authenticated managers unless a stronger policy applies. Earlier writers could persist arbitrary lists, so the first policy publication requires operator review.

The shipped YAML and operator guide use the fixed §2 interfaces. A simulated host comparison and disposable SQL rehearsal need no new Python symbols.

---

## Scope

**Ladder**: M4: policies and docs · R7 · Existing policy format at `policies/slugs.yaml:24`. Does NOT Exist `slug:grant_apikey` (query: `rg slug:grant_apikey policies`) · AC7, AC10 · Two policy entries and operator guidance · ~20 LOC (module estimate)

- Ship the two management policies and test their order, scope and subjects.
- Document editing, safe rollout, example host rules and guarded bulk SQL. Verify the examples without touching a live deployment.

**NOT in scope**: Installing host execution rules, changing package requirements, applying production DDL or editing the wiki.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `policies/slugs.yaml` | MODIFY | Add the management deny and allow |
| `tests/policies/test_default_policies_load.py` | MODIFY | Pin default grant rules |
| `docs/API_KEY_GROUPS.md` | CREATE | Operator and host guide |
| `policies/HARDENING.md` | MODIFY | Link the upgrade procedure |
| `docs/PBAC_PROGRAMMATIC.md` | MODIFY | Describe the new PBAC action |
| `CHANGES.rst` | MODIFY | Release notes |

---

## Codebase Contract (Anti-Hallucination)

Verified at `e8efb826`. Recheck the named anchors after dependency commits.

### Verified Imports

```python
from pathlib import Path
import yaml
```

The existing test uses Path and imports yaml locally. Read the same POLICY_DIR and existing defaults.yaml. The guide's `get_api_key_slugs` import is the planned §2 interface and must stay in documentation.

### Existing Signatures to Use

- `tests/policies/test_default_policies_load.py:97` · `test_slugs_management_closed_by_default` — `def test_slugs_management_closed_by_default():`

### Does NOT Exist

- No shipped `slug:grant_apikey` policies or host reload hook exist.
- `admin_full_access` at priority 100 does not by itself restrict this new action. The soft baseline can match it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "policies/slugs.yaml",
      "action": "MODIFY"
    },
    {
      "path": "tests/policies/test_default_policies_load.py",
      "action": "MODIFY"
    },
    {
      "path": "docs/API_KEY_GROUPS.md",
      "action": "CREATE"
    },
    {
      "path": "policies/HARDENING.md",
      "action": "MODIFY"
    },
    {
      "path": "docs/PBAC_PROGRAMMATIC.md",
      "action": "MODIFY"
    },
    {
      "path": "CHANGES.rst",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/policies/test_default_policies_load.py#test_slugs_management_closed_by_default"
  ]
}
```

---

## Implementation Notes

Follow the language of each existing document. Preserve priority 10/30 for the existing management pair and priority 100 in defaults.yaml. Keep the API-key execution example exclusively in docs. Use the literal YAML and both SQL examples in §3 M4.

Use the installed environment and run tests from the feature checkout with `PYTHONPATH=.` so imports resolve to that checkout. Keep helpers private and use typed signatures and Google-style docstrings.

---

## Implementation Blueprint

### Steps (in order)

1. Add only the two enforcing grant policies so existing management and execution decisions remain stable.
2. Assert their exact scope and priorities against the shipped files, because an overly broad allow would break the group restriction.
3. Document the two permission gates and the rollout order before giving the bulk example, because a well-formed old mark may never have been approved.
4. Run the isolated rehearsal and capture outcomes so the upgrade procedure is verifiable without a live host.

### `policies/slugs.yaml` (MODIFY)

```yaml
# occurrences: 1 (grep -Fc "  - name: management_groups_allow" policies/slugs.yaml)
# verified: policies/slugs.yaml:24 | `  - name: management_groups_allow`
# BEFORE management_groups_allow, within policies
  - name: deny_apikey_grant_by_default
    effect: deny
    description: "Opening a query to API keys is denied by default, admins included."
    resources: ["slug:*"]
    actions: ["slug:grant_apikey"]
    subjects:
      groups: ["*"]
    priority: 110
    enforcing: true

  - name: superusers_grant_apikey
    effect: allow
    description: "Groups that may change attributes.api_key_groups."
    resources: ["slug:*"]
    actions: ["slug:grant_apikey"]
    subjects:
      groups: [superuser]
    priority: 120
    enforcing: true
```

**Why**: Both entries outrank general management policies. Host execution is a separate decision.

### `tests/policies/test_default_policies_load.py` (MODIFY)

```python
# occurrences: 1 (grep -Fc "def test_slugs_management_closed_by_default():" tests/policies/test_default_policies_load.py)
# verified: tests/policies/test_default_policies_load.py:97 | `def test_slugs_management_closed_by_default():`
# AFTER the existing management test, keep its assertions intact.
def test_apikey_grant_policies() -> None:
    """Check enforcing grant policies against the shipped admin priority."""
    import yaml

    # FILL IN: load slugs.yaml and defaults.yaml via POLICY_DIR and assert AC7.
```

**Why**: Parsing the real YAML detects misplaced entries and accidental changes to action scopes.

### `docs/API_KEY_GROUPS.md` (CREATE)

```markdown
# API-key groups on stored queries

## Editing a definition
# FILL IN: §2 default-store example, validation limits, keep/change/clear table,
# legacy behavior, both JSON errors with retries, visibility, move and deletion.

## Host integration
Copy the complete Python example from §2 New Public Interfaces into a fenced code block here.
Use its example mapping for the simulated publication check. The guide runs no application imports.

# FILL IN: AC6 exclusions and one-SELECT result. Copy §3 M4 execution YAML.
# Explain verified selector support, priorities and preserving session/bearer decisions.

## First publication and rolling upgrades
# FILL IN: include all four M4 steps and inventory SQL, including rollback to old writers.

## Approved bulk updates
# FILL IN: include the complete M4 guarded SQL and explain all three statuses.

## Reloads
# FILL IN: empty/failed reads, refresh on grant changes, move, delete and slug reuse.
```

**Why**: Keeping operator and host steps together makes the approval boundary explicit.

### `policies/HARDENING.md` (MODIFY)

```markdown
# occurrences: 1 (grep -Fc "### navigator-auth 1.0.0" policies/HARDENING.md)
# verified: policies/HARDENING.md:304 | `### navigator-auth 1.0.0`
# BEFORE the verified heading, in Spanish
### Grupos de claves de API
# FILL IN: require both grant policies, including custom directories, and link
# ../docs/API_KEY_GROUPS.md for the AC10 rollout before activation.
```

**Why**: Custom policy directories can miss the new deny.

### `docs/PBAC_PROGRAMMATIC.md` (MODIFY)

```markdown
# occurrences: 1 (grep -Fc "slug:manage" docs/PBAC_PROGRAMMATIC.md)
# verified: docs/PBAC_PROGRAMMATIC.md:213 | `| `slug:manage` | `slug:<slug>` | `POST/PUT/PATCH/DELETE /api/v1/management/queries*`, `POST /api/v1/management/queries/{slug}/move` |`
# AFTER the verified slug:manage row, preserve the existing column layout
| `slug:grant_apikey` | `slug:<slug>` | Change API-key groups after slug:manage (superuser group by default) |
```

**Why**: The capability governs grant changes without replacing management or execution checks.

### `CHANGES.rst` (MODIFY)

```rst
# occurrences: 1 (grep -Fc "Unreleased" CHANGES.rst)
# verified: CHANGES.rst:1 | `Unreleased`
# AFTER the Unreleased underline, before the first version heading
* FILL IN: summarize grant permissions, legacy attributes rejection and the
  operator review required before first publication. Refer to docs/API_KEY_GROUPS.md.
```

**Why**: Operators need to see the rollout requirement before upgrading.

### FILL IN checklist

- [ ] Assert the exact enforcing pair and preserve existing rule tests (AC7).
- [ ] Complete §3 M4 examples and links, with no placeholder text in published docs (AC10).
- [ ] Record both SQL results and simulated publication decisions (AC10).

---

## Acceptance Criteria

- [ ] AC7 — Only slug:grant_apikey on slug:* receives the enforcing wildcard deny at 110 and superuser group allow at 120. An admin and the flag alone confer no grant authority.
- [ ] AC10 — All four documents cover their M4 changes. Require navigator-auth ≥ 1.1.0 and verified auth_methods support. Scope both host rules to apikey and slug:execute, with the deny above general allows and higher allows for literal eligible slugs and owner groups. Never fall back to group-only rules.
- [ ] AC10 — Drain or upgrade writers, finish outstanding writes, pause unguarded writes, inventory even excluded marks and require explicit superuser approval. Disable generated allows until eligible pairs match. Repeat on rollback. Empty reads remove allows, failures preserve the last good rules or deny alone on first load.
- [ ] AC10 — Show that bulk writes replace grants and bypass authorization and logging. Use the configured table, retain unrelated object keys and identify skipped or missing targets.
- [ ] AC9 — Run `ruff check tests/policies/test_default_policies_load.py` and the validation commands below. Record any skips or expected failures.

---

## Validation Commands

- `pytest tests/policies/test_default_policies_load.py -q`

---

## Test Specification

- `test_apikey_grant_policies` — `slugs.yaml` denies above `admin_full_access` and allows only `superuser` above that deny

Run §4's M4 rehearsal on a disposable PostgreSQL table. Inventory old, approved, malformed and MultiQuery marks. Simulate pending review, an old writer, failed read, mismatch and successful comparison after cleanup. Expand the bulk VALUES to eight targets. Expect two updates (SQL NULL and object), five skips (JSON null, string, number, boolean, array) and one missing. Verify the scheduler and all skipped values remain unchanged. Record results separately from pytest.

---

## Agent Instructions

1. Start with `$sdd-start TASK-995` in the main checkout. Work only in the FEAT-190 feature worktree it provisions or reuses.
2. Read the spec, confirm dependencies are done in `sdd/tasks/index/query-slug-apikey-groups.json` and verify the codebase contract. Record the in-progress state through the workflow.
3. Complete the blueprint within the declared files. Resolve all FILL IN items before running validation and committing only scoped changes.
4. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD. Inspect and commit the resulting SDD state.

---

## Completion Note

Pending workflow finalization.
