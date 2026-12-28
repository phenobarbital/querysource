---
id: F022
query_id: "Q036"
type: read
intent: "Tenant resolution logic."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-022]
---

# F022 — tenants.py: QueryStore / QueryIdentity / LoadedDefinition and the TenantRegistry snapshot (tenant = discovered definitions table)

## Summary

`querysource/tenants.py` (434 lines; lines 1-200 read, rest from the wiki outline). Frozen dataclasses: `QueryStore(database_namespace, schema, table, has_program_slug, columns)` = one physical definitions table; `QueryIdentity(store, slug)`; `LoadedDefinition(identity, runtime: QueryModel, revision)`; `DefinitionPage(rows, total)`; `TenantOwnerEnvelope` (frozen v1 wire contract for remote workers). `TenantRegistry` publishes one immutable snapshot per QuerySource initialization (`discover` L171-369), `resolve(selector)` L394-413 resolves an exact tenant selector and never falls back from an explicit name, `stores()` L415-417 lists eligible stores including the configured default. Handlers reach it via `request.app["qs_tenant_registry"]` and thread the selector through `request["qs_tenant"]` — never through query conditions.

## Citations

- path: `querysource/tenants.py`
  lines: 29-41
  symbol: `QueryStore`
  excerpt: |
        ``has_program_slug`` is ``"program_slug" in columns`` at discovery: when
        True the stored ``program_slug`` is persisted and used as-is; when False
        it is runtime-derived from ``schema`` and never persisted.
        """
    
        database_namespace: str
        schema: str
        table: str
        has_program_slug: bool
        columns: frozenset[str]
    # (excerpt = lines 32-41)

- path: `querysource/tenants.py`
  lines: 44-58
  symbol: `QueryIdentity / LoadedDefinition`
  excerpt: |
    @dataclass(frozen=True)
    class QueryIdentity:
        """A saved definition identity; aliases never replace its slug."""
    
        store: QueryStore
        slug: str
    
    
    @dataclass(frozen=True)
    class LoadedDefinition:
    # (excerpt = lines 44-53)

- path: `querysource/tenants.py`
  lines: 69-84
  symbol: `TenantOwnerEnvelope`
  excerpt: |
        version: Literal[1]
        database_namespace: str
        schema: str
        table: str
        contract: Literal["legacy", "tenant"]
    # (excerpt = lines 80-84)

- path: `querysource/tenants.py`
  lines: 110-112
  symbol: `is_configured_default`
  excerpt: |
    def is_configured_default(store: QueryStore) -> bool:
        """Return True when ``store`` is the configured QS_QUERIES_SCHEMA/QS_QUERIES_TABLE table."""
        return (store.schema, store.table) == (QueryModel.Meta.schema, QueryModel.Meta.name)

- path: `querysource/tenants.py`
  lines: 115-122
  symbol: `TenantRegistry.__init__`
  excerpt: |
    class TenantRegistry:
        """One immutable published snapshot per QuerySource initialization."""
    
        def __init__(self) -> None:
            """Initialize an empty registry."""
            self._stores: tuple[QueryStore, ...] = ()
            self._diagnostics: tuple[Mapping[str, Any], ...] = ()
            self._default_store: QueryStore | None = None

- path: `querysource/handlers/tenant.py`
  lines: 200-214
  symbol: `TenantQueryHandler._prepare (selector -> store -> PBAC -> definition)`
  excerpt: |
            tenant = request.match_info.get("tenant")
            store = _resolve_or_raise(self._registry(request), tenant)
            slug = str(request.match_info.get("slug") or "").split(":", 1)[0]
            request["qs_tenant"] = tenant
            await self._enforce_owned_slug(
                request, identity=QueryIdentity(store=store, slug=slug), action="slug:execute"
            )
            definition = await self._load_definition(request, store, slug)
            request["qs_definition"] = definition
    # (excerpt = lines 205-213)

- path: `querysource/handlers/tenant.py`
  lines: 313-317
  symbol: `TenantQueryHandler.query (tenant never reaches conditions)`
  excerpt: |
            # Tenant selector never reaches query conditions (AC-4) — it is
            # threaded to QS/MultiQS construction only via request['qs_tenant']
            # (read by QueryService.query/QueryHandler.query, both MODIFY
            # targets of this task), never merged into params/conditions.
            request["qs_tenant"] = tenant

## Notes

- For OData the tenant dimension suggests one service root per tenant (e.g. `/api/v1/{tenant}/odata/`) plus a default-store root; each root has its own service document and `$metadata`. Tenant stores are evaluated with a detached PBAC evaluator so decisions do not leak across same-named slugs.
- In tenant stores, a `PROGRAMS` principal is allowed only if the tenant name is among its `programs` (FC-011) — this is the existing "credential -> allowed tenant" rule.
- Not read (outline only): `TenantRegistry.discover`, `resolve`, `stores`, `diagnostics`, `quote_identifier` L431-434; `resolve_request_store` in `querysource/handlers/tenant.py` L26-131.
