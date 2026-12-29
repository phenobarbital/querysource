# TASK-984: Entity schema models and resolver

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-981, TASK-983
**Assigned-to**: unassigned

---

## Context

Spec §2 "Data Models" and §3 Module 4. Defines `EdmProperty` / `EntitySchema` and the `SchemaResolver` that decides which slugs are entity sets, who may see them and what their typed schema is. It is the security core of discovery (review findings R2, R5, R6): one lookup path for the service document, `$metadata` and direct reads.

---

## Scope

- Define `EdmProperty` and `EntitySchema` (frozen pydantic models) exactly as in spec §2.
- Implement `SchemaResolver` with `visible`, `resolve_definition`, `get`, `_describe`, `invalidate` following every rule of spec §3 Module 4.
- Pure helpers: `entity_set_name(slug, attributes)`, `odata_attributes(definition)` (strict `enabled is True`), `build_schema(definition, columns)` (key / `stable_order` / `__rowid` / `<partition>_date` validation).
- Tests: `test_schema_declared_wins`, `test_schema_prepare_requires_types`, `test_schema_name_collision`, `test_schema_cache_ttl`, `test_odata_schema_eligibility`.

**NOT in scope**: HTTP responses, PBAC `slug:execute` / `datasource:use` / `driver:use` enforcement calls (the handler, TASK-991, makes them between `resolve_definition` and `get`, and for discovery through the `authorize` callback of `visible`), CSDL (TASK-986).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/schema.py` | CREATE | Models and resolver |
| `tests/odata/test_schema.py` | CREATE | Unit tests with stub store and provider |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
import asyncio, logging, re, time
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from aiohttp import web
from pydantic import BaseModel                                     # verified: querysource/handlers/describe.py:12
from querysource.tenants import LoadedDefinition                   # verified: querysource/tenants.py:53-58
from querysource.auth.slug_visibility import (                     # verified: slug_visibility.py:100, :176, :184, :259
    build_program_predicate, filter_visible, legacy_store, resolve_principal,
)
from querysource.conf import QS_DESCRIBE_COLUMNS_TIMEOUT           # verified: querysource/conf.py:398
from querysource.queries.qs import QS                              # verified: querysource/handlers/qsurl.py:15
from querysource.odata.errors import ODataError                    # created by TASK-981
from querysource.odata.edm import EDM_TYPES, edm_type              # created by TASK-983
```

### Existing Signatures to Use
```python
# querysource/tenants.py:53
@dataclass(frozen=True)
class LoadedDefinition:
    identity: QueryIdentity; runtime: QueryModel; revision: str

# querysource/auth/slug_visibility.py
async def resolve_principal(request: web.Request, session: Any | None) -> Principal:        # line 100
def legacy_store() -> DescribeStore:                                                        # line 176 (the default store)
def build_program_predicate(principal: Principal, store: DescribeStore, param_index: int = 1) -> ProgramPredicate:  # line 184
    # ProgramPredicate: .deny_all, .sql, .args  (class at line 59)
async def filter_visible(request, principal, slugs: Iterable[str], primary_action: str,
                         fallback_action: str | None = None, *, detached: bool = False) -> list[str]:  # line 259

# querysource/handlers/describe.py — the pattern to mirror
async def _load_visible(self, request, principal, store, slug)      # lines 104-152: exists-SQL + predicate + store.loader + can_access
async def columns(self, request)                                    # line 299: QS(...) -> asyncio.wait_for(qs.build_provider(), QS_DESCRIBE_COLUMNS_TIMEOUT)
                                                                    #           -> provider.describe_columns()   (lines 315-329)
# querysource/providers/abstract.py:307   async def describe_columns(self) -> list[dict]   # [{'name', 'type'}]
# querysource/models.py:55                QueryModel.attributes: Optional[dict] (jsonb)
# querysource/providers/sql.py:143-145    raw SQL definitions bypass parser conditions -> must be excluded
```

### Does NOT Exist
- ~~a typed schema or key column on `QueryModel`~~ — only `attributes` (jsonb) and `columns_definition: List[str]`
- ~~a function listing every default-store definition~~ — **(unverified — check before use)**: read `QueryDescribe` list handlers in `querysource/handlers/describe.py` for the listing SQL and reuse its predicate handling
- ~~how a definition is marked raw~~ — **(unverified — check before use)**: read `querysource/providers/sql.py:102-106,143-145` and `QueryModel` (`querysource/models.py:49-75`) for the field (`raw_query` or equivalent) before writing the eligibility test
- ~~how `LoadedDefinition` is obtained for the default store~~ — **(unverified — check before use)**: see `querysource/queries/qs.py:231-253`
- ~~`filter_visible` fallback for OData~~ — call it with `"slug:execute"` and no fallback action

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/schema.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/test_schema.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/tenants.py#LoadedDefinition",
    "sym:querysource/auth/slug_visibility.py#resolve_principal",
    "sym:querysource/auth/slug_visibility.py#build_program_predicate",
    "sym:querysource/auth/slug_visibility.py#filter_visible"
  ]
}
```

---

## Implementation Notes

- Async throughout; no blocking I/O. Use `self.logger`.
- SQL identifiers and predicates follow `_load_visible`: bound arguments only, never interpolated values.
- The cache stores `EntitySchema` objects only, with a monotonic timestamp; it never stores a visibility decision or a failure. Declared schemas are keyed `(store, slug, revision, "")`. Prepared schemas are keyed `(store, slug, revision, cache_scope)` and are neither read nor written when `cache_scope` is `None` or empty.
- `visible` awaits `authorize(definition)` for every survivor **before** `get`, so before any cache read or prepare. A refusal omits the set. `authorize` is a required keyword argument with no default. Test with a warm cache that a refused definition is omitted without `get`.
- **Candidates (stored definition only; never resolve a provider or datasource here).** Exclude `is_raw`, `provider` equal to `"multi"`, `"semantic"`, `"http"` or `"rest"` (`EXTERNAL_PROVIDERS`), an empty `query_raw`, and anything not opted in. Any other `provider` value, including a datasource name, is a candidate. Collisions are computed over all candidates, before caller filtering.
- **Actual provider (in `get`, which runs after authorization).** Build it once as `_describe` does (`QS(..., definition=definition)`, `build_provider()`, `get_source()`, always `close()`). It qualifies when it is an instance of `sqlProvider`, `mysqlProvider` or `sqlserverProvider` and not of `scylladbProvider`, and is not raw. Otherwise raise `ODataError("not_found")`; `visible` omits it. The unresolved-placeholder test applies on this provider to declared and prepared schemas alike. A cache hit skips all of it.
- **Column types.** Call `describe_columns()` only when `type(provider).describe_columns is not BaseProvider.describe_columns` (today `pgProvider` and `bigqueryProvider`, so also `db`). Otherwise the slug needs declared columns: the base method runs the query with `LIMIT 0`.
- Load default-store definitions through `DefinitionRepository` (`repo.registry.resolve(None)`, then `await repo.get(QueryIdentity(store=store, slug=slug))`), built as `get_definition_repository` does (`querysource/interfaces/connections.py:479-497`). `legacy_store().loader` returns a bare `QueryModel`, not a `LoadedDefinition`.
- A collision of entity-set names drops both slugs from the name map before any caller filtering; log one warning per pair.
- Unknown or hidden set → `ODataError("not_found", ...)` with a message that does not reveal whether the slug exists.
- `enabled` must be the JSON boolean `true`: `attributes["odata"]["enabled"] is True`.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Write the two models — *why*: four other tasks import them and their fields are fixed by the spec.
2. Write the pure helpers and test them first — *why*: eligibility rules are the bulk of the logic and need no I/O.
3. Read the three "unverified" items of the contract and record what you find in the Completion Note — *why*: the listing SQL, the raw flag and the `LoadedDefinition` loader must be reused, not reinvented.
4. Write `SchemaResolver` — *why*: it composes the helpers with the visibility functions.

### `querysource/odata/schema.py` (CREATE)
```python
"""Entity-set eligibility, visibility and typed schemas for the OData front-end."""
from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from aiohttp import web
from pydantic import BaseModel

from ..tenants import LoadedDefinition
from .errors import ODataError

IDENT_RE: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ROWID = "__rowid"


class EdmProperty(BaseModel, frozen=True):
    """One CSDL property."""
    name: str
    column: str
    edm_type: str
    nullable: bool = True
    precision: int | None = None
    scale: int | None = None
    virtual: bool = False


class EntitySchema(BaseModel, frozen=True):
    """Typed schema of one exposed slug at one definition revision."""
    entity_set: str
    slug: str
    properties: tuple[EdmProperty, ...]
    key: tuple[str, ...]
    stable_order: tuple[str, ...] = ()
    partition_column: str | None = None
    timezone: str = "UTC"
    revision: str
    source: Literal["declared", "prepare"]

    def property(self, name: str) -> EdmProperty | None:
        """Return the property with this OData name, or None."""
        return next((p for p in self.properties if p.name == name), None)


def odata_attributes(attributes: dict | None) -> dict | None:
    """Return attributes["odata"] when its "enabled" is the boolean True, else None."""
    # FILL IN: strict `is True` check; non-dict values give None — bounded by test_odata_explicit_opt_in.
    raise NotImplementedError


def entity_set_name(slug: str, odata: dict) -> str:
    """Declared name, or the slug with [^A-Za-z0-9_] -> "_" and a leading digit prefixed with "_"."""
    # FILL IN: validate the result with IDENT_RE; raise ODataError("schema", ...) when invalid.
    raise NotImplementedError


def build_schema(entity_set: str, slug: str, revision: str, odata: dict,
                 described: list[dict] | None) -> EntitySchema:
    """Build and validate the schema from declared columns or from described ones.

    Raises:
        ODataError: kind "schema" naming the slug and the reason (missing order, untyped column,
            nullable or missing key field, invalid zone, virtual-name collision, invalid identifier).
    """
    # FILL IN: every validation of spec §3 Module 4 "Properties" through "Append <partition>_date".
    raise NotImplementedError


@dataclass(frozen=True)
class SchemaAccess:
    """Answer of the handler's provider authorization for one definition."""
    allowed: bool
    cache_scope: str | None = None


Authorizer = Callable[[LoadedDefinition], Awaitable[SchemaAccess]]


class SchemaResolver:
    """Entity-set listing and schema resolution for the default store."""

    def __init__(self, *, ttl: int, logger: logging.Logger) -> None:
        self.ttl = ttl
        self.logger = logger
        self._cache: dict[tuple[str, str, str, str], tuple[float, EntitySchema]] = {}

    async def visible(self, request: web.Request, session: Any | None, *,
                      authorize: Authorizer) -> list[EntitySchema]:
        """Schemas of every exposed slug the caller may execute, sorted by entity_set."""
        # FILL IN: candidates -> name map (drop collisions) -> program predicate -> filter_visible
        # ("slug:execute", no fallback) -> await authorize(definition) -> get(cache_scope=access.cache_scope)
        # per allowed survivor; a slug whose schema fails is omitted and logged — bounded by AC1.
        raise NotImplementedError

    async def resolve_definition(self, request: web.Request, session: Any, entity_set: str) -> LoadedDefinition:
        """Eligibility, collision and program checks for one name; hidden or absent -> not_found."""
        # FILL IN: same lookup path as visible(); never touches the schema cache — bounded by R2.
        raise NotImplementedError

    async def get(self, request: web.Request, definition: LoadedDefinition, *,
                  cache_scope: str | None = None) -> EntitySchema:
        """Schema for this revision (cache rules in Implementation Notes) or ODataError("not_found")."""
        # FILL IN: cache lookup with TTL, else declared columns or self._describe; store on success only.
        raise NotImplementedError

    async def _describe(self, request: web.Request, definition: LoadedDefinition) -> list[dict]:
        """[{name, type}] via QS(...).build_provider() and provider.describe_columns(), under timeout."""
        # FILL IN: mirror querysource/handlers/describe.py:315-329; always close the QS; reject
        # unresolved placeholders as that method does.
        raise NotImplementedError

    def invalidate(self, slug: str | None = None) -> None:
        """Drop the cached schemas of one slug, or all."""
        if slug is None:
            self._cache.clear()
            return
        for key in [k for k in self._cache if k[1] == slug]:
            del self._cache[key]
```
**Why**: Models and signatures are fixed by spec §2 and §3 Module 4 (the handler calls `resolve_definition` → PBAC → `get` in that order). The helpers are module-level so they can be tested without a request. `stable_order`, `partition_column` and `timezone` defaults keep construction in other tasks' tests short.

### FILL IN checklist
- [ ] `odata_attributes`, `entity_set_name`, `build_schema` — pure validation
- [ ] `SchemaResolver.visible` / `resolve_definition` — one shared candidate path
- [ ] `SchemaResolver.get` / `_describe` — cache and prepare
- [ ] the three unverified contract items — read, then record in the Completion Note
- [ ] `tests/odata/test_schema.py` — the five named tests

---

## Acceptance Criteria

- [ ] Only `enabled is True` exposes a slug; `"true"`, `1`, `null`, missing → not exposed.
- [ ] Raw SQL, multi-query, semantic and external definitions are never candidates, even with declared columns; a definition whose actual provider is not parser-backed SQL is `not_found` from `get` and absent from `visible`.
- [ ] Building the candidate map resolves no provider or datasource.
- [ ] A provider without its own `describe_columns` is never asked for columns.
- [ ] Declared columns are used without a prepare call; a prepared column without type hides the slug with a logged reason.
- [ ] Two slugs with one entity-set name are both unreachable.
- [ ] A schema without `key` and without `stable_order`, with a nullable key field, an invalid zone or a virtual-name collision is rejected.
- [ ] `__rowid` is appended only for `stable_order` without `key`; `<partition>_date` only for a date or timestamp partition column.
- [ ] A second `get` within the TTL for the same revision does not prepare for a declared schema, or for a prepared one with the same `cache_scope`; a new revision, another scope or no scope does.
- [ ] A definition refused by `authorize` is absent from `visible`, also with a warm cache.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_schema.py -q`

---

## Test Specification

```python
# tests/odata/test_schema.py
import pytest
from querysource.odata.errors import ODataError
from querysource.odata.schema import build_schema, entity_set_name, odata_attributes

DECLARED = {"enabled": True, "key": ["sale_id"], "partition_column": "created_at", "timezone": "UTC",
            "columns": [{"name": "sale_id", "type": "Edm.Int64", "nullable": False},
                        {"name": "created_at", "type": "Edm.DateTimeOffset", "precision": 6}]}

@pytest.mark.parametrize("flag", [None, False, "true", 1, {}])
def test_opt_in_is_strict(flag):
    assert odata_attributes({"odata": {"enabled": flag}}) is None

def test_schema_declared_wins():
    schema = build_schema("Sales", "sales", "r1", DECLARED, None)
    assert schema.source == "declared" and schema.key == ("sale_id",)
    assert schema.property("created_at_date").virtual is True

# also: test_schema_prepare_requires_types, test_schema_name_collision (resolver with a stub store),
# test_schema_cache_ttl (monkeypatched clock, counting _describe), test_odata_schema_eligibility (parametrised rejections)
```

---

## Agent Instructions

1. Work in the FEAT-188 feature worktree
   (`parrot sdd worktree ensure --slug querysource-powerbi --feature-id FEAT-188`), never on `dev`.
2. Read the spec section named in Context. Check every `Depends-on` task is `done` in
   `sdd/tasks/index/querysource-powerbi.json`.
3. Re-verify the Codebase Contract before writing code; if something moved, fix the contract first.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands.
5. Stage only the files this task lists. Close with
   `parrot sdd task close TASK-984 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-984
- Feature: querysource-powerbi
- Implementation SHA: a37ac8ae30b758405a2c2a21d3a510d7cc1cfa3e
- Closed at (UTC): 2026-12-29T14:27:05+00:00
- Fix commits: 9617ca515214675a4e919accbdcc3863ee44d079

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| contract_findings | Listing: query_slug select on attributes.odata.enabled; raw flag: QueryModel.is_raw; loader: DefinitionRepository.get |
| declared_nullability | a declared key or stable_order column must say nullable false; omitting it is rejected |
| deferred | issue:6a52a4cb3093 |
| merge_tier | after the review fix: 229 passed, only the 2 failures and 8 errors of issue:3b86ce370b7e |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 (gpt-6.1-terra stopped on missing contract imports) · Duration: 382s · Tokens: n/a |
