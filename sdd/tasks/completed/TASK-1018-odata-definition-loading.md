# TASK-1018: One definition query and one probe fewer per OData request

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-1017
**Assigned-to**: unassigned
**Discovered-from**: `issue:6a52a4cb3093`
**Discovered-from**: `issue:3b8c99eaa7c7`

---

## Context

`SchemaResolver._visible_definitions` lists the enabled slugs and then calls `repo.get` once per slug, on discovery and
on every page of every entity set: N+1 queries for N published slugs. `entity_set` then builds a provider in
`_provider_access` and a second identical one in `resolve_capabilities`, before the one that runs. All enabled
definitions are still needed on each request, because collisions are decided over the whole store and visibility must
never be cached; only the number of round trips and probes can go down.

## Scope

- Add one repository read that returns every OData-enabled definition of a store, and use it in `_visible_definitions`.
- Return the provider's capabilities from the authorization probe and drop the `resolve_capabilities` call in `entity_set`.

**NOT in scope**: caching definitions, names or visibility; the program-predicate query; `QSUrlService.resolve_capabilities`
itself (qsurl uses it); the schema probe of `SchemaResolver._describe`, which is already cached.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/repositories/definitions.py` | MODIFY | `odata_enabled`; share row loading with `get` |
| `querysource/odata/schema.py` | MODIFY | use it; `SchemaAccess` carries capabilities |
| `querysource/handlers/odata.py` | MODIFY | `_provider_access`, `entity_set` |
| `tests/odata/test_schema.py` | MODIFY | stub store and round-trip test |
| `tests/handlers/test_odata_service.py` | MODIFY | stub store, capabilities on the probe |
| `tests/handlers/test_odata_wiring.py` | MODIFY | `SchemaAccess` fixture |
| `tests/tenants/test_odata_enabled_definitions.py` | CREATE | repository read |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from datamodel.exceptions import ValidationError   # as in querysource/odata/schema.py; NEW in definitions.py
```

### Existing Signatures to Use
```python
# querysource/repositories/definitions.py — DefinitionRepository
async def get(self, identity: QueryIdentity) -> LoadedDefinition
def _row_to_persisted(self, row, store) -> tuple[dict, str | None]
def _runtime_model(self, persisted, store, legacy_program_slug) -> QueryModel
def _qualified_table(store)                         # used by every read here
self.connection_factory                             # `async with await self.connection_factory() as conn:`
conn.fetch_all(sql, *args)
# querysource/odata/schema.py
@dataclass(frozen=True) class SchemaAccess: allowed: bool; cache_scope: str | None = None
# provider instance (QS._qs): .capabilities: frozenset[str], .residual_scan: bool
```

### Does NOT Exist
- ~~`repo.get_many` / `repo.list` returning `LoadedDefinition`~~ — `list` returns raw projections and is paginated.
- ~~`X | None` or `from __future__ import annotations` in `definitions.py`'s models~~ — read that module's docstring first.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/repositories/definitions.py", "action": "MODIFY"},
    {"path": "querysource/odata/schema.py", "action": "MODIFY"},
    {"path": "querysource/handlers/odata.py", "action": "MODIFY"},
    {"path": "tests/odata/test_schema.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_service.py", "action": "MODIFY"},
    {"path": "tests/handlers/test_odata_wiring.py", "action": "MODIFY"},
    {"path": "tests/tenants/test_odata_enabled_definitions.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:querysource/repositories/definitions.py#DefinitionRepository.get",
    "sym:querysource/odata/schema.py#SchemaResolver._visible_definitions",
    "sym:querysource/odata/schema.py#SchemaAccess",
    "sym:querysource/handlers/odata.py#ODataService._provider_access",
    "sym:querysource/handlers/odata.py#ODataService.entity_set"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Split `get` into fetch plus `_load(identity, row)` — *why*: the revision must be computed in one place, or a
   continuation token would change meaning between the two reads.
2. Add `odata_enabled`, then use it in the resolver.
3. Move capabilities to `SchemaAccess`, then update the stubs.

### `querysource/repositories/definitions.py` (MODIFY)
```python
    def _load(self, identity: QueryIdentity, row: Mapping[str, Any]) -> LoadedDefinition:
        """Build the detached runtime model and revision of one persisted row."""
        # Move here the body of `get` that follows its `if row is None` block, unchanged.

    async def odata_enabled(self, store: QueryStore) -> tuple[LoadedDefinition, ...]:
        """Return every definition published through OData, by slug, in one query.

        A row that does not validate is logged and omitted.
        """
        sql = (
            f"SELECT * FROM {self._qualified_table(store)} "
            """WHERE "attributes"->'odata'->'enabled' = to_jsonb($1::boolean) ORDER BY "query_slug" """
        )
        async with await self.connection_factory() as conn:
            rows = await conn.fetch_all(sql, True)
        loaded = []
        for row in rows or []:
            identity = QueryIdentity(store=store, slug=row["query_slug"])
            try:
                loaded.append(self._load(identity, row))
            except ValidationError:
                _logger.warning("Omitting invalid stored definition for slug %r", identity.slug)
        return tuple(loaded)
```

### `querysource/odata/schema.py` (MODIFY)
```python
@dataclass(frozen=True)
class SchemaAccess:
    """Answer of the handler's provider authorization for one definition."""

    allowed: bool
    cache_scope: str | None = None
    capabilities: frozenset[str] = frozenset()
    residual_scan: bool = True
```
In `_visible_definitions`, replace the slug query and the `repo.get` try/except with
`for definition in await repo.odata_enabled(store):` and `slug = definition.identity.slug`. Keep the rest of the loop,
the collision rule and the later program query. `table` is still used below; remove the imports that become unused.

### `querysource/handlers/odata.py` (MODIFY)
`_provider_access` returns `SchemaAccess(True, scope, provider.capabilities, provider.residual_scan)`, read from
`query._qs` before the probe is closed. `entity_set` passes `access.capabilities` to `_pushdown_limits` and
`access.residual_scan` to `split`. FILL IN: failure behaviour — bounded by: a probe that cannot be built still answers
a sanitised 500 and is closed.

**Why**: the probe and the removed call build the same definition with the same empty conditions, so the capabilities
are equal. The execution query is still authorised on its own, as spec §2 step 5 requires.

### FILL IN checklist
- [ ] stubs gain `odata_enabled`; `Env.caps` moves to the probe's `_qs`; assertions on `resolve_capabilities` become assertions on the number of probes
- [ ] a test with three published slugs: one definition read per request and exactly one probe per page
- [ ] repository tests: bound argument, invalid row omitted, revision equal to `get`'s for the same row

## Acceptance Criteria

- [ ] A request issues one definition query whatever the number of published slugs.
- [ ] A page builds one authorization probe and one execution provider once its schema is cached.
- [ ] A slug disabled between two requests disappears from the second (AC1); collisions still hide both slugs.
- [ ] `ruff check` passes on every touched Python file.

## Validation Commands

- `pytest tests/tenants/test_odata_enabled_definitions.py -q`
- `pytest tests/odata/test_schema.py -q`
- `pytest tests/handlers/test_odata_service.py -q`
- `pytest tests/handlers/test_odata_wiring.py -q`

## Completion Note


- Task: TASK-1018
- Feature: querysource-powerbi
- Implementation SHA: 040b71045a6b5761d57ca59a8f79c68184d83ffc
- Closed at (UTC): 2026-12-29T20:43:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| checks | merge tier 2300 passed, 3 skipped; engine lint not performed (black missing); definition query not run against a real Postgres (stubs) |
| reuse | Decision R2: _load and _qualified_table reused; odata_enabled is the only new method |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 162s · Tokens: 119633 total |
