---
id: F071
query_id: "Q007"
type: wiki_page
intent: "Per-tenant queries doc: tenant/program model for credential → allowed slugs (brief §5.6)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FW-007]
---

# F071 — Tenant = schema-owned queries store; program_slug is the legacy grouping; both feed slug visibility

## Summary

docs/PER_TENANT_QUERIES.md defines the ownership model the OData endpoint must respect. A tenant is a PostgreSQL schema holding its own `queries` table (physical identity = database, schema, table); the legacy store is `public.queries`, which persists `program_slug`, while tenant stores derive `program_slug = store.schema` at runtime (`QueryStore.has_program_slug`, FEAT-176). The same slug may exist in several stores, so a slug alone is not a unique entity-set name across tenants. HTTP execution for tenants is `TenantQueryHandler` on `/api/v1/{tenant}/queries/{slug}` (GET/POST execute, HEAD/PATCH columns, `/test` dry-run); it never mutates definitions. Dispatch is kind-aware: a definition is multi iff `runtime.provider == 'multi'` and then runs through `QueryHandler`/`MultiQS`, otherwise through `QueryService`/`QS`. Authorization (`_enforce_owned_slug`, `slug:execute`) runs before the definition is loaded and an unauthorized caller gets 404 for both missing and existing slugs. Tenant selector rules: none → registry default store, explicit tenant → exact registered schema, explicit `public` → literal `public.queries`; the `management` schema is excluded and slug suffixes `:meta`/`:insert` are reserved.

## Citations

- path: `docs/PER_TENANT_QUERIES.md`
  wiki_page_id: `querysource::file:docs/PER_TENANT_QUERIES.md`
  excerpt: |
    | Field | Legacy store | Tenant store |
    | `program_slug` | Persisted | **Not persisted** — derived at runtime from owner schema |
    ...
    FEAT-176: the shape is a single flag, `QueryStore.has_program_slug`, computed at
    discovery as `"program_slug" in columns`

- path: `querysource/handlers/tenant.py`
  lines: 277-305
  symbol: `TenantQueryHandler.service_query`
  wiki_page_id: `querysource::sym:querysource/handlers/tenant.py#TenantQueryHandler.service_query`
  excerpt: |
    Allow verified API keys only for single stored queries in the default store.

## Notes

- Consequence for the brief's "credential → client → allowed slugs": there is no dedicated "client" entity in QuerySource; the existing axes are (a) tenant store (schema), (b) `program_slug` on the legacy store, (c) PBAC policies on `slug:<name>` resources by groups/roles, (d) `user_filter_options` row filters (FW-009). The OData service root probably needs a tenant in the path (`/odata/{tenant}/`) to keep entity-set names unique.
- The wiki page is truncated after the run-as transfer section of the move procedure; nothing below that point was seen.
- [cross-lane: type=read, intent=docs/PBAC_PROGRAMMATIC.md — how a non-session principal (QSPrincipal) is passed to QS, relevant for mapping an Entra token/API key to PBAC identity]
- [cross-lane: type=read, intent=querysource/handlers/tenant.py — _prepare, route registration and how qs_tenant / qs_definition are stashed]
