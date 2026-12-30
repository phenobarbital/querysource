# TASK-1024: Finish the shared source check on OData and qsurl, and let prepared schemas be cached

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-1019, TASK-993 (both done)
**Assigned-to**: unassigned
**Discovered-from**: `issue:c176a67a818d`
**Discovered-from**: `issue:d4c4e2d21d58`

---

## Context

FEAT-192 (PR #721) already made `qsurl.py` and `odata.py` call `AbstractHandler._enforce_source_use`, so a denial on
`driver:pg` or `driver:bigquery` is enforced now. The rest of the issue is still open:

- `ODataService._enforce_source_pbac` survives as a wrapper that discards the helper's result and reads
  `query._provider.driver`. `QS._provider` is a provider *class* and no provider class declares `driver`, so the value
  is always `None`, `_provider_access` never builds a cache scope, and a prepared schema is described again on every
  request.
- The existing test hides this: its stub probe declares `_provider=SimpleNamespace(driver="pg")`, which real code lacks.
- No test denies a driver other than `db` through these two handlers, and the release notes do not mention the change.
- `_provider_access` reads the protected `query._qs`; `QS.get_source()` returns the same object.

## Scope

- Delete `_enforce_source_pbac`; call `_enforce_source_use` from `_provider_access` and `entity_set`.
- Build the cache scope from the user and the datasource name.
- Use `query.get_source()` in `_provider_access` and drop the pylint disable.
- Remove the misleading stub attribute; add the denial and cache tests; add the release note.

**NOT in scope**: `querysource/handlers/abstract.py` and `querysource/handlers/qsurl.py` (already correct, tests only);
`querysource/odata/schema.py`; definition-store outages (TASK-1025).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/odata.py` | MODIFY | remove the wrapper, cache scope, `get_source()` |
| `tests/handlers/test_odata_service.py` | MODIFY | stubs, denial tests, schema-cache test |
| `tests/handlers/test_odata_wiring.py` | MODIFY | patched method name |
| `tests/handlers/test_qsurl_service.py` | MODIFY | denial tests |
| `CHANGES.rst` | MODIFY | release note under Unreleased |

## Codebase Contract (Anti-Hallucination)

Verified at `3fdc2dde` (origin/dev).

### Verified Imports
```python
from aiohttp import web                              # tests/handlers/test_qsurl_service.py
from unittest.mock import AsyncMock, MagicMock       # tests/handlers/test_qsurl_service.py
```

### Existing Signatures to Use
```python
# querysource/handlers/abstract.py — AbstractHandler
async def _source_driver(self, datasource: str) -> str                      # line 374; the lookup to stub in tests
async def _enforce_sources(self, request, datasources, drivers=..., ...)    # no-op when request.app["security"] is None
async def _enforce_source_use(self, request: web.Request, query: Any) -> tuple[str | None, str | None]   # line 467
#   non-semantic provider -> (definition provider name, None): the driver is checked but NOT returned
#   raises web.HTTPNotFound on a denial
async def _enforce_pbac(self, request, *, resource_type, resource_name, action)

# querysource/queries/qs.py:167 — QS
def get_source(self): return self._qs

# querysource/odata/schema.py — SchemaResolver.get
#   a falsy cache_scope means "do not cache" for a prepared (undeclared) schema
```

### Does NOT Exist
- ~~`driver` on a provider class or instance~~ — only the semantic provider has `_driver`.
- ~~a non-None driver from `_enforce_source_use` for a pg or bigquery slug~~ — see above; never require it.
- ~~`CHANGELOG.md`~~ — the file is `CHANGES.rst`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/handlers/odata.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_service.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_wiring.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_qsurl_service.py", "action": "MODIFY"},
    {"path": "CHANGES.rst", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/handlers/odata.py#ODataService._enforce_source_pbac",
    "sym:querysource/handlers/odata.py#ODataService._provider_access",
    "sym:querysource/handlers/odata.py#ODataService.entity_set"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Remove `_provider=SimpleNamespace(driver="pg")` from the stub probe and run
   `test_one_definition_read_and_one_probe_per_page` — *why*: it must fail (`schema_probes` is 2), proving the defect.
2. Edit the handler, then the stubs — *why*: that same test must then pass with no change to its assertions.
3. Add the denial tests and the release note.

### `querysource/handlers/odata.py` (MODIFY)
```python
# `_enforce_source_pbac` occurs 3 times (lines 183, 224, 326): delete the method, replace both calls.
# In `_provider_access`:
            try:
                datasource, _ = await self._enforce_source_use(request, query)
            except web.HTTPNotFound:
                return SchemaAccess(False)
            provider = query.get_source()
            capabilities, residual_scan = provider.capabilities, provider.residual_scan
        # `finally` block unchanged
        scope = json.dumps([str(identity.user_id), str(datasource)]) if datasource else None
        return SchemaAccess(True, scope, capabilities, residual_scan)

# In `entity_set`, inside the existing try / except web.HTTPNotFound:
                    await self._enforce_source_use(request, query)
```
**Why**: the datasource name determines the driver, so the driver adds nothing to the key. Do not resolve it again
only for the key: that is another lookup per request. The user stays in the key because credentials can be per user.
Access is still checked on every request before the cache is read; the cache must never replace that check. Correct
the `Returns:` text of `_provider_access`, which says datasource *and driver*. Keep `json` imported (still used).

### `tests/handlers/test_odata_service.py` (MODIFY)
```python
# `Env._probe` (line ~181): name the provider stub, expose it through get_source, drop `_provider`.
        source = SimpleNamespace(
            _definition=SimpleNamespace(provider="warehouse"), capabilities=self.caps, residual_scan=True
        )
        probe = SimpleNamespace(
            build_provider=AsyncMock(side_effect=self.probe_failure),
            _qs=source,
            get_source=lambda: source,
            close=AsyncMock(),
        )
# `test_odata_execution_object_is_authorized` (lines 321, 328): `_enforce_source_pbac` -> `_enforce_source_use`.


@pytest.mark.parametrize(("provider", "driver"), [("pg", "pg"), ("warehouse", "bigquery")])
async def test_denied_driver_hides_the_entity_set(monkeypatch, provider, driver):
    """A denial on the real driver of the slug answers 404 and never executes."""
    # FILL IN: use the real `_enforce_sources` (Env replaces it), `app["security"]` set, `_source_driver` stubbed to
    # return `driver`, and `_enforce_pbac` denying only driver:use on `driver` — bounded by: 404 `not_found`,
    # `env.queries == []`, and the slug absent from `await env.names()`.


async def test_prepared_schema_is_cached_per_user(monkeypatch):
    """The second page of one user reuses the schema; another user prepares it again."""
    # FILL IN — bounded by: `env.schema_probes` 1 after two reads by one user, 2 after a read by another user.
```

### `tests/handlers/test_odata_wiring.py` (MODIFY)
```python
# occurrences: 1 (line 98)
    monkeypatch.setattr(handler, "_enforce_source_use", AsyncMock(return_value=("warehouse", None)))
```

### `tests/handlers/test_qsurl_service.py` (MODIFY)
```python
@pytest.mark.parametrize(("provider", "driver"), [("pg", "pg"), ("warehouse", "bigquery")])
async def test_denied_driver_is_404(provider, driver):
    """A denial on the real driver of the slug stops the query before any output."""
    # FILL IN: `_handler()` with `_source_driver` stubbed, `resolve_capabilities` and `get_source` stubbed as in
    # `test_q_not_in_conditions`, `_request({"security": object()})`, `_enforce_pbac` denying only driver:use on
    # `driver` — bounded by: web.HTTPNotFound is raised and `DataOutput` is never built.
```

### `CHANGES.rst` (MODIFY)
Add this after the last bullet of `OData endpoint for Power BI`, before the `5.4.0` heading:
```rst
Datasource and driver policies
------------------------------

- ``datasource:use`` and ``driver:use`` are now checked on the real datasource and
  driver of a stored query, also for qsurl and OData. The driver used to be checked
  as ``driver:db``. A policy that allows only ``driver:db`` starts to deny queries on
  other drivers, such as ``pg`` or ``bigquery``: review ``driver:use`` rules before upgrading.
```

### FILL IN checklist
- [ ] OData denial test for a pg and a bigquery slug, discovery included
- [ ] per-user schema-cache test
- [ ] qsurl denial test for a pg and a bigquery slug

## Acceptance Criteria

- [ ] `_enforce_source_pbac`, `query._qs` and `query._provider` no longer appear in `querysource/handlers/odata.py`.
- [ ] A prepared schema is described once per user, datasource and revision within the TTL.
- [ ] Denying `driver:use` on `pg` or `bigquery` answers 404 on both endpoints, also when the schema is already cached.
- [ ] `CHANGES.rst` states the effect on policies that allow only `driver:db`.
- [ ] `ruff check` passes on every touched Python file.

## Validation Commands

- `pytest tests/handlers/test_odata_service.py -q`
- `pytest tests/handlers/test_odata_wiring.py -q`
- `pytest tests/handlers/test_qsurl_service.py -q`
- `pytest tests/handlers/test_source_use_checks.py -q`

## Completion Note


- Task: TASK-1024
- Feature: querysource-powerbi
- Implementation SHA: 120c0843eddc02b0e43f662dd615edd5523b1fca
- Closed at (UTC): 2026-12-30T00:33:37+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Blueprint step 1 was stale (that test passes without the stub _provider because its definition declares columns); the new cache test failed before the fix. Diff-scoped lint/format pass NOT performed: black missing (exit 127); ruff check passed. |
| reuse | Reuse AbstractHandler._enforce_source_use and QS.get_source() (R2 + R6); no new helper. Residual risk: a datasource whose driver is reconfigured keeps its cached schema until TTL or a new revision. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 104s · Tokens: 79474 total |
