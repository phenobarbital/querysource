# TASK-1009: One helper for datasource:use and driver:use

**Feature**: FEAT-192 — MultiQuery access parity: source checks, caller identity and per-user database credentials
**Spec**: `sdd/specs/handlers-multi-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:19805cc60f72`
**Discovered-from**: `issue:ba2123d007f5`

---

## Context

Spec §2.4 (M3). `driver:use` is always evaluated on `db` because no provider declares `driver`. Another feature switches `qsurl.py` and `odata.py` to this helper later, so its signature is agreed and fixed.

---

## Scope

- Add `_enforce_source_use` and `_enforce_sources` to `AbstractHandler`.
- Use the first in `QueryService.query` and delete the inline copy.

**NOT in scope**: `handlers/multi.py` (TASK-1010), `handlers/qsurl.py` and `handlers/odata.py` (another feature).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/abstract.py` | MODIFY | Two methods |
| `querysource/handlers/service.py` | MODIFY | Use the helper |
| `tests/handlers/test_source_use_checks.py` | CREATE | Helper tests |
| `tests/auth/test_service_apikey.py` | MODIFY | Outdated expectations (Implementation Notes) |
| `tests/auth/test_service_troctoken.py` | MODIFY | Outdated expectations (Implementation Notes) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.auth import ResourceType  # verified: querysource/handlers/multi.py:19
from querysource.connections import QueryConnection  # verified: querysource/semantic/dialects.py — import inside the method
```

### Existing Signatures to Use
```python
# querysource/handlers/abstract.py
async def _enforce_pbac(self, request, resource_type, resource_name: str, action: str) -> None:  # line 335; HTTPNotFound on deny
# querysource/interfaces/connections.py
async def get_datasource(self, name: str):  # line 357; driver object, or False
EXTERNAL_PROVIDERS = ('http', 'rest', )  # line 45
```

### Does NOT Exist
- ~~`provider.driver`~~ — only the semantic provider has `_driver`.
- ~~`_enforce_source_use` in `AbstractHandler`~~ — you create it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/handlers/service.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_source_use_checks.py",
      "action": "CREATE"
    },
    {
      "path": "tests/auth/test_service_apikey.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/auth/test_service_troctoken.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/abstract.py#AbstractHandler",
    "sym:querysource/handlers/service.py#QueryService.query"
  ]
}
```

---

## Implementation Notes

- Existing tests that expect `driver:db` for a non-`db` provider encode the defect: change them and say so in the Completion Note.

---

## Implementation Blueprint

### Steps (in order)
1. Add the driver rule as a private method and test it alone.
2. Add both public checks.
3. Replace the block in `service.py` — *why*: one implementation (AC6).

### `querysource/handlers/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def _enforce_owned_slug(' querysource/handlers/abstract.py)
# insert before `async def _enforce_owned_slug(` (verified: querysource/handlers/abstract.py:370)
    async def _source_driver(self, datasource: str) -> str:
        """Return the driver name that ``driver:use`` is checked on.

        ``db`` stays ``db`` (documented in policies/HARDENING.md), a registered datasource gives its own
        driver, and any other provider gives its own name.
        """
        # FILL IN: same precedence as Connection.get_provider; no lookup for "db", "semantic" or EXTERNAL_PROVIDERS

    async def _enforce_sources(
        self, request: web.Request, datasources: Iterable[str], drivers: Iterable[str] = ()
    ) -> None:
        """Check ``datasource:use`` on every name, then ``driver:use`` on every driver.

        Raises:
            web.HTTPNotFound: A check is denied, or a datasource cannot be looked up.
        """
        if request.app.get("security") is None:
            return
        # FILL IN: sorted, unique names; a lookup error is logged by type and becomes HTTPNotFound — AC6

    async def _enforce_source_use(self, request: web.Request, query) -> tuple[str | None, str | None]:
        """Check the datasource and driver of a built query, and return their names.

        A name is None when the query does not report it; ``db`` is checked in that case.
        """
        # FILL IN: name from query._qs._definition.provider; the semantic provider reports _datasource_name and _driver
```
**Why**: The signature of `_enforce_source_use` is a contract with another feature: do not change it.

### `querysource/handlers/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '# PBAC: enforce datasource:use and driver:use after provider is resolved.' querysource/handlers/service.py)
# replace the block that starts at `# PBAC: enforce datasource:use and driver:use after provider is resolved.` (verified: querysource/handlers/service.py:376)
                # PBAC: enforce datasource:use and driver:use after provider is resolved.
                await self._enforce_source_use(request, query)
```
**Why**: Removes the first copy.

### FILL IN checklist
- [ ] Precedence — AC6
- [ ] Lookup error — AC6
- [ ] Semantic names — keep today's `datasource:use` resource for semantic slugs unless a test proves it wrong

---

## Acceptance Criteria

- [ ] Spec AC6 holds for `service.py`.
- [ ] With `app['security']` unset, no datasource lookup runs.
- [ ] A datasource `sales` with driver `bigquery` is checked as `datasource:sales` and `driver:bigquery`.

---

## Validation Commands

- `pytest tests/handlers/test_source_use_checks.py -q`
- `pytest tests/handlers/test_queryservice_pbac_smoke.py -q`
- `pytest tests/auth/test_service_apikey.py -q`
- `pytest tests/auth/test_service_troctoken.py -q`

---

## Test Specification

```python
@pytest.mark.parametrize(("provider", "driver"), [("db", "db"), ("sales", "bigquery"), ("mysql", "mysql")])
async def test_driver_name_rule(provider: str, driver: str) -> None: ...


async def test_lookup_error_is_404() -> None: ...


async def test_no_lookup_without_pbac() -> None: ...
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-multi-tech-debt --feature-id FEAT-192`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1009 handlers-multi-tech-debt verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1009
- Feature: handlers-multi-tech-debt
- Implementation SHA: 49e7b1562a5f1d7fffdf304c8d68e651592a96d5
- Closed at (UTC): 2026-12-29T22:44:30+00:00
- Fix commits: b0172b98773569cfbb66ea3a3494aeb0b6374d6c, 713318117d5d56297dd7b031f23bdbccfdd8cf8c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 2 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 · Duration: 712s · Tokens: n/a |
