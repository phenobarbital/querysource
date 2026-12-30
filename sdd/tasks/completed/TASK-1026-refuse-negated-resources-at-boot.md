# TASK-1026: Refuse `!` resource exclusions at PBAC boot

**Feature**: FEAT-196 — Refuse `!` resource exclusions in YAML PBAC policies at boot
**Spec**: `sdd/specs/auth-pbac-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:5f8606549bde`

---

## Context

Implements spec §3 Module 1 (the only module). A YAML policy with `resources: ["slug:*", "!slug:secret"]`
boots today and the `!` entry is ignored, so the ALLOW covers `secret` (`issue:5f8606549bde`, vulnerability,
major; reproduced on 2026-12-30 with navigator-auth 1.1.0). navigator-auth's `PolicyLoader` reads
`"!slug:secret"` as a pattern of the unknown type `"!slug"`, which matches nothing, and builds no DENY.

The fix refuses such a policy directory at boot, in `_check_policies`.

---

## Scope

**Ladder**: R7 · reuses `_check_policies` (`querysource/auth/pbac.py:57`) · est. 25 LOC

- Add the private function `_refuse_negated_resources(policy)` to `querysource/auth/pbac.py`, above
  `_check_policies`.
- Call it from `_check_policies` for every policy, before `adapter.from_policy(policy)`.
- Update the `_check_policies` docstring to mention the new refusal.
- Add a note in Spanish to `policies/HARDENING.md` (end of "Semántica de matching").
- Write `tests/auth/test_pbac_negated_resources.py`.

**NOT in scope**:
- Supporting `!` (building a `<name>_negated` DENY).
- `PDP.reload_policies()` and anything inside navigator-auth.
- A scalar `resources:` string (`issue:53c079b29051`).
- Rejecting unknown resource types in general.
- Any change to `setup_pbac` itself: its `except Exception` already logs the `ValueError` and returns
  `(None, None, None)`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/auth/pbac.py` | MODIFY | add `_refuse_negated_resources`, call it from `_check_policies` |
| `policies/HARDENING.md` | MODIFY | say that `!` stops the boot; show the deny-policy alternative |
| `tests/auth/test_pbac_negated_resources.py` | CREATE | tests for AC1–AC4 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.auth import setup_pbac  # verified: tests/auth/test_pbac_strict_boot.py:13
from querysource.auth.pbac import _refuse_negated_resources  # created by this task
from querysource.services import QuerySource  # verified: tests/auth/test_pbac_strict_boot.py:49
from aiohttp import web  # verified: tests/auth/test_pbac_strict_boot.py:11
```

### Existing Signatures to Use
```python
# querysource/auth/pbac.py:57
def _check_policies(policies: list, adapter: Any) -> None:
    names: set[str] = set()
    for policy in policies:                                   # :68
        if policy.name in names:
            raise ValueError(f"Policy name '{policy.name}' is declared twice")
        names.add(policy.name)
        result = adapter.from_policy(policy)                  # :72
        if result.skipped:
            raise ValueError(f"Policy '{policy.name}' cannot be loaded: {result.reason}")

# querysource/auth/pbac.py:77 — catches the ValueError at :188 and logs
# "PBAC bootstrap failed building PDP/Guardian: %s" on logger "querysource.auth.pbac"
def setup_pbac(app: web.Application, policy_dir: str = "policies", cache_ttl: int = 300)

# navigator_auth/abac/policies/resources.py:79 (navigator-auth 1.1.0, read-only, do not import)
@dataclass
class ResourcePattern:
    resource_type: ResourceType   # a ResourceType member (has .value), the raw text for an unknown type, or "*"
    pattern: str

# A policy read by PolicyLoader keeps its entries in `policy._resource_patterns: list[ResourcePattern]`.
# Observed for resources ["slug:*", "!slug:secret", " !slug:x"]:
#   ResourcePattern(resource_type=<ResourceType.SLUG: 'slug'>, pattern='*')
#   ResourcePattern(resource_type='!slug', pattern='secret')
#   ResourcePattern(resource_type=' !slug', pattern='x')
# "!secret" (no ":") gives resource_type '*' and pattern '!secret'.

# tests/auth/test_pbac_strict_boot.py:42 — copy this helper's four monkeypatch lines
def _configure(monkeypatch, policy_dir: str, *, strict: bool) -> None
```

### Does NOT Exist
- ~~`ResourcePolicy.resources` holding the YAML entries~~ — it is `None` for a policy read by `PolicyLoader`
- ~~`ResourcePolicy.raw_resources` holding the YAML entries~~ — it is `[]` for a policy read by `PolicyLoader`
- ~~`ResourcePattern.negated`~~ — the dataclass has `resource_type`, `pattern` and `_regex` only
- ~~a `<name>_negated` policy after boot~~ — `PolicyLoader` and `PolicyAdapter.from_policy` build none
- ~~a module-level navigator-auth import in `querysource/auth/pbac.py`~~ — forbidden; a test checks it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/auth/pbac.py", "action": "MODIFY"},
    {"path": "policies/HARDENING.md", "action": "MODIFY"},
    {"path": "tests/auth/test_pbac_negated_resources.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:querysource/auth/pbac.py#_check_policies"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- No new import in `querysource/auth/pbac.py`. The function reads attributes of the objects it receives.
- Fail closed: a policy whose `_resource_patterns` is missing or is not a list is refused.
- Strip whitespace before testing for `!`. Test both the resource type and the pattern.
- A `ResourceType` member is shown by its `.value` in the error text; a plain string is shown as it is.
- Tests use the real `setup_pbac` over `tmp_path`. No mock of navigator-auth.

### References in Codebase
- `tests/auth/test_pbac_strict_boot.py` — test style, YAML fixture text, `_configure` helper
- `policies/HARDENING.md` §3.1 — the shape of a deny policy to show as the alternative

---

## Implementation Blueprint

### Steps (in order)
1. Add `_refuse_negated_resources` above `_check_policies` — *why*: the spec fixes its name, signature and
   error texts.
2. Call it inside the loop of `_check_policies`, before `adapter.from_policy` — *why*: the refusal must happen
   before the PDP is built, so nothing is registered on the app.
3. Extend the `_check_policies` docstring — *why*: it lists what the function refuses.
4. Add the note to `policies/HARDENING.md` — *why*: AC7; authors must know `!` stops the boot.
5. Write the tests and run the Validation Commands — *why*: AC1–AC6.

### `querysource/auth/pbac.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _check_policies(policies: list, adapter: Any) -> None:' querysource/auth/pbac.py)
# BEFORE — insert above `def _check_policies(policies: list, adapter: Any) -> None:` (verified: querysource/auth/pbac.py:57)
def _refuse_negated_resources(policy: Any) -> None:
    """Refuse a policy that lists a ``!`` resource exclusion.

    Args:
        policy: A policy read by navigator-auth's ``PolicyLoader``.

    Raises:
        ValueError: A resource entry starts with ``!``, or the policy's
            resource patterns cannot be read.
    """
    # SECURITY (FEAT-196): navigator-auth's PolicyLoader ignores "!" entries, so
    # an ALLOW would grant what its author meant to exclude.
    patterns = getattr(policy, "_resource_patterns", None)  # noqa: SLF001
    if not isinstance(patterns, list):
        raise ValueError(
            f"Policy '{policy.name}': cannot read its resource patterns to check for '!' exclusions"
        )
    for entry in patterns:
        rtype = getattr(entry.resource_type, "value", entry.resource_type)
        # FILL IN: raise ValueError when str(rtype) or str(entry.pattern), stripped of
        # whitespace, starts with "!" — bounded by AC1, AC2. The message is exactly:
        # f"Policy '{policy.name}' lists the resource exclusion '{rtype}:{entry.pattern}': "
        # "'!' is not supported in YAML policies; write a separate deny policy with a higher priority"
```
```python
# occurrences: 1 (verified: grep -c '        result = adapter.from_policy(policy)' querysource/auth/pbac.py)
# BEFORE — insert above `        result = adapter.from_policy(policy)` (verified: querysource/auth/pbac.py:72)
        _refuse_negated_resources(policy)
```
**Why**: the spec's §3 Interface Skeleton fixes the signature and both error texts. Reading
`_resource_patterns` is the only way to see the entries of a loaded policy; the `isinstance` guard makes a
navigator-auth rename stop the boot instead of disabling the check. Do not change `setup_pbac`.

Also change the first docstring line of `_check_policies` to
`"""Refuse a policy set with a repeated name, a ``!`` resource exclusion or an unsupported restriction.`
and its `Raises` text to `A name is repeated, a resource entry starts with ``!``, or the adapter rejects a policy.`

### `policies/HARDENING.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '> `effect` debe ir en \*\*minúsculas\*\* (`allow` / `deny`).' policies/HARDENING.md) -->
<!-- AFTER — insert below `> `effect` debe ir en **minúsculas** (`allow` / `deny`).` (verified: policies/HARDENING.md:53), after one blank line -->
> **Exclusiones con `!` (FEAT-196)**: un recurso que empieza por `!` (por ejemplo `"!slug:secret"`)
> **no está soportado**. QuerySource rechaza el directorio de políticas al arrancar
> (`PBAC bootstrap failed ...`, y con `QS_PBAC_STRICT_BOOT` el servicio no inicia).
> Para excluir un recurso, escribe una política `deny` aparte con mayor `priority`:
```
FILL IN: below the note, add a short YAML example of that deny policy (name, `effect: deny`,
`resources: ["slug:secret"]`, `actions`, `subjects`, a `priority` above the allow) — bounded by AC7 and by
the style of §3.1 in the same file.

**Why**: the file is the operator guide for policies and is written in Spanish.

### `tests/auth/test_pbac_negated_resources.py` (CREATE)
```python
"""FEAT-196 TASK-1026: a ``!`` resource exclusion in a YAML policy never boots."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from aiohttp import web

from querysource.auth import setup_pbac
from querysource.auth.pbac import _refuse_negated_resources

_POLICY = """
version: "1.0"
defaults:
  effect: deny
policies:
  - name: p
    effect: {effect}
    resources: {resources}
    actions: ["slug:execute"]
    subjects:
      groups: ["g"]
    priority: 1
"""


def _write(tmp_path, resources: str, effect: str = "allow") -> str:
    (tmp_path / "p.yaml").write_text(_POLICY.format(effect=effect, resources=resources))
    return str(tmp_path)


@pytest.mark.parametrize(
    "entry",
    ['"!slug:secret"', '" !slug:secret"', '"!secret"', '"slug:!secret"'],
)
def test_negated_resource_fails_the_bootstrap(tmp_path, caplog, entry) -> None:
    """Every form of a ``!`` entry is refused and logged."""
    app = web.Application()
    with caplog.at_level(logging.ERROR, logger="querysource.auth.pbac"):
        result = setup_pbac(app, policy_dir=_write(tmp_path, f'["slug:*", {entry}]'))
    # FILL IN: assert result == (None, None, None), app.get("security") is None, and one
    # record's getMessage() contains "Policy 'p'" and "'!' is not supported" — bounded by AC1, AC2


def test_policy_without_exclusion_boots(tmp_path) -> None:
    """The same policy with only ``slug:*`` still boots."""
    # FILL IN: setup_pbac over _write(tmp_path, '["slug:*"]') registers app["security"] — bounded by AC5


def test_deny_policy_with_exclusion_is_refused(tmp_path) -> None:
    """The refusal does not depend on the effect."""
    # FILL IN: effect="deny" with '["slug:*", "!slug:secret"]' returns (None, None, None) — bounded by AC1


def test_strict_boot_raises(monkeypatch, tmp_path) -> None:
    """With QS_PBAC_STRICT_BOOT on, QuerySource.setup raises."""
    # FILL IN: copy the four monkeypatch.setattr lines of
    # tests/auth/test_pbac_strict_boot.py::_configure (strict=True), then
    # QuerySource(lazy=True).setup(web.Application()) raises RuntimeError
    # matching "PBAC bootstrap returned None" — bounded by AC3


def test_unreadable_patterns_are_refused() -> None:
    """A policy object without ``_resource_patterns`` is refused (fail closed)."""
    with pytest.raises(ValueError, match="cannot read its resource patterns"):
        _refuse_negated_resources(SimpleNamespace(name="p"))
```
**Why this shape**: the tests drive the real bootstrap, as `tests/auth/test_pbac_strict_boot.py` does, so they
also prove that navigator-auth still exposes `_resource_patterns`. Import `QuerySource` inside the strict-boot
test, as that file does.

### FILL IN checklist
- [ ] `pbac.py::_refuse_negated_resources` — the `!` test and the `raise`; bounded by AC1, AC2
- [ ] `HARDENING.md` — the YAML example of the deny policy; bounded by AC7
- [ ] `test_negated_resource_fails_the_bootstrap` — assertions; bounded by AC1, AC2
- [ ] `test_policy_without_exclusion_boots` — body; bounded by AC5
- [ ] `test_deny_policy_with_exclusion_is_refused` — body; bounded by AC1
- [ ] `test_strict_boot_raises` — body; bounded by AC3

---

## Acceptance Criteria

- [ ] **AC1** The four `!` forms do not boot: `setup_pbac` returns `(None, None, None)` and registers nothing.
- [ ] **AC2** The logged error names the policy and the entry and contains `'!' is not supported`.
- [ ] **AC3** With `QS_PBAC_STRICT_BOOT` on, `QuerySource.setup` raises `RuntimeError`.
- [ ] **AC4** A policy object whose resource patterns cannot be read is refused with `ValueError`.
- [ ] **AC5** The shipped policies still boot (`tests/policies/test_default_policies_load.py`).
- [ ] **AC6** `querysource/auth/pbac.py` imports no navigator-auth module at import time.
- [ ] **AC7** `policies/HARDENING.md` says that a `!` entry stops the boot and shows the deny-policy alternative.
- [ ] **AC8** `ruff check querysource/auth/pbac.py tests/auth/test_pbac_negated_resources.py` is clean.
- [ ] **AC9** No public symbol, file or dependency beyond this task's file table.

---

## Validation Commands

- `pytest tests/auth/test_pbac_negated_resources.py -q`
- `pytest tests/auth/test_pbac_strict_boot.py -q`
- `pytest tests/auth/test_pbac_bootstrap.py -q`
- `pytest tests/auth/test_pbac_runtime.py -q`
- `pytest tests/policies/test_default_policies_load.py -q`

---

## Test Specification

See the CREATE block for `tests/auth/test_pbac_negated_resources.py` in the Implementation Blueprint.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug auth-pbac-fixes --feature-id FEAT-196`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/auth-pbac-fixes.json` → `"in-progress"` (set `started_at`) and commit
   only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `FILL IN` marker
7. **Verify** all acceptance criteria — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-1026 auth-pbac-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-1026
- Feature: auth-pbac-fixes
- Implementation SHA: a8c986fce84e5fc142b4bf041cad9f42217f36b6
- Closed at (UTC): 2026-12-30T00:51:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 · Duration: 374.6s · Tokens: n/a |
