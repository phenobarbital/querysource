# TASK-962: `dba` default policy, hardening guide and changelog

**Feature**: FEAT-185 — Protect public.datasources and its credentials
**Spec**: `sdd/specs/fix-permissions-datasource.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 3. With PBAC on, `admin_full_access` covers only `superuser` and `admin`, so a `dba` would pass the
group gate and then get 403 from `_check_datasource_read`. The new restrictions also need documenting for operators.

---

## Scope

- Add the `dba_datasource_management` policy to `policies/defaults.yaml`.
- Add `test_dba_policy` to `tests/policies/test_default_policies_load.py`.
- Document the restrictions, the upgrade step and the recommended `REVOKE` in `policies/HARDENING.md` (Spanish, like the file) and `CHANGES.rst` (English).

**NOT in scope**: running the `REVOKE` anywhere; changing `admin_full_access`; any Python source.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `policies/defaults.yaml` | MODIFY | New `dba` policy |
| `policies/HARDENING.md` | MODIFY | New subsection on datasource writes |
| `CHANGES.rst` | MODIFY | Unreleased entry |
| `tests/policies/test_default_policies_load.py` | MODIFY | Policy test |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `57035424`. Use these exact names. If you need something not listed, verify it first.

### Verified Imports
```python
import yaml  # imported inside each test in this file
```

### Existing Signatures to Use
```python
# tests/policies/test_default_policies_load.py:6
POLICY_DIR = Path(__file__).parent.parent.parent / "policies"
# policies/defaults.yaml: top-level keys version, defaults, policies (a list); admin_full_access is the only policy
```

### Does NOT Exist
- ~~`datasource:write`~~, ~~`datasource:manage`~~: no such actions; the gate handles writes
- ~~a `dba` policy anywhere in `policies/`~~: this task adds the first one
- ~~a `wiki/` directory~~: documentation lives in the two files above

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "policies/defaults.yaml",
      "action": "MODIFY"
    },
    {
      "path": "policies/HARDENING.md",
      "action": "MODIFY"
    },
    {
      "path": "CHANGES.rst",
      "action": "MODIFY"
    },
    {
      "path": "tests/policies/test_default_policies_load.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/policies/test_default_policies_load.py#test_defaults_admin_policy_grants_management_actions"
  ]
}
```

---

## Implementation Notes

- Do not set `enforcing`: sites must be able to restrict `dba` with a higher-priority policy.
- Checked while planning: with this exact policy, a `dba` session passes `_check_datasource_read` and `analysts` gets 403.
- This task documents what the other FEAT-185 tasks implement. Describe behaviour, not code.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Append the policy. *Why*: it is the last item of the list, so appending keeps the diff minimal.
2. Add the test. *Why*: it pins the grant to exactly two actions.
3. Write both documents. *Why*: deployments with their own policy directory do not receive the new policy.

### `policies/defaults.yaml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -cF '    enforcing: true' policies/defaults.yaml)
# AFTER — append below `    enforcing: true` (last line, verified: policies/defaults.yaml:37)

  - name: dba_datasource_management
    effect: allow
    description: "DBA group may read and list datasources; writes are also gated by group."
    resources: ["datasource:*"]
    actions: ["datasource:read", "datasource:list"]
    subjects:
      groups: [dba]
    priority: 50
```
**Why**: read and list are what `DatasourceView` evaluates. `datasource:use` is left out because running queries is a different grant.

### `policies/HARDENING.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF 'cometido de la API *describe*. Sin' policies/HARDENING.md) -->
<!-- AFTER — insert below the line `cometido de la API *describe*. Sin ...` (verified: policies/HARDENING.md:48) -->

### Escritura de datasources (FEAT-185)

<!-- FILL IN (Spanish): the items below - bounded by spec §5 "CHANGES.rst and HARDENING.md state ..." -->
<!-- 1. PUT/POST/DELETE need the superuser, admin or dba group, with PBAC on or off; 401 / 403 / WARNING. -->
<!-- 2. public.datasources is protected: no destination, hook, raw query, slug or variable can write to it, for anyone. -->
<!-- 3. Custom policy directories must add the dba policy (show the YAML). -->
<!-- 4. The recommended REVOKE for the read-only role, and that the SQL check cannot see writes inside functions or views. -->
```
**Why**: the section sits next to the table of actions, where operators look for who may do what.

### `CHANGES.rst` (MODIFY)
```rst
.. occurrences: 1 (verified: grep -cF 'Unreleased' CHANGES.rst)
.. AFTER — insert below the ``==========`` underline of ``Unreleased`` (verified: CHANGES.rst:1-2)

Datasource writes are restricted and credentials are hidden (FEAT-185)
----------------------------------------------------------------------

.. FILL IN: a bullet per behaviour change - bounded by spec §5 and §7 "Known Risks":
.. group gate (401/403), clients without a user session, protected table and how to find affected slugs,
.. dba policy for custom directories, REVOKE, redacted responses, "omit unchanged credentials on POST".
```
The documented statement is exactly:
```sql
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.datasources FROM <PG_USER>;
```
**Why**: replace the comment lines with the final text; do not leave them in the files.

### `tests/policies/test_default_policies_load.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_defaults_admin_policy_grants_management_actions():' <file>)
# AFTER — append at the end of the file, below that test (verified: test_default_policies_load.py:130-144)
def test_dba_policy():
    """FEAT-185: dba may read and list datasources, and nothing else."""
    import yaml
    with open(POLICY_DIR / "defaults.yaml") as f:
        data = yaml.safe_load(f)
    pol = next(p for p in data["policies"] if p["name"] == "dba_datasource_management")
    assert pol["effect"] == "allow"
    assert pol["resources"] == ["datasource:*"]
    assert set(pol["actions"]) == {"datasource:read", "datasource:list"}
    assert pol["subjects"] == {"groups": ["dba"]}
    assert pol["priority"] == 50
    assert not pol.get("enforcing")
```
**Why**: comparing the whole action set catches an accidental extra grant.

### FILL IN checklist
- [ ] `policies/HARDENING.md`: text of the four items; bounded by spec §5
- [ ] `CHANGES.rst`: bullets; bounded by spec §5 and §7

---

## Acceptance Criteria

- [ ] `defaults.yaml` loads and contains the policy exactly as above
- [ ] Both documents cover the restriction, the protected table, the custom-directory step and the `REVOKE`
- [ ] No template comments are left in the documents
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/policies/test_default_policies_load.py -q`

---

## Test Specification

See `test_dba_policy` in the blueprint. The existing tests in the file must keep passing.

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug fix-permissions-datasource --feature-id FEAT-185`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/fix-permissions-datasource.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-962 fix-permissions-datasource verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 59267ca2-adac-4487-9498-43d21ea85b65
**Date**: 2026-12-24
**Notes**: Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 109.8s · Tokens: n/a. Review fix 342f5af0: removed a duplicated changelog bullet. Merge-tier validation green.

**Deviations from spec**: none
