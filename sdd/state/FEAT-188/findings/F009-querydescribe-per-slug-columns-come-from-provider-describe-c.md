---
id: F009
query_id: "Q032"
type: read
intent: "Describe handler: is there per-slug column/type metadata to build $metadata from."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-009]
---

# F009 — QueryDescribe: per-slug columns come from provider.describe_columns() (prepare, never execute) — typed only on pgProvider

## Summary

`querysource/handlers/describe.py` (FEAT-148) exposes `GET /api/v1/queries/describe` (paginated list of visible slugs), `/{slug}/describe` (definition + derived variables) and `/{slug}/columns`. `columns()` is the only existing per-slug schema source: it builds a `QS`, calls `provider.describe_columns()` under `QS_DESCRIBE_COLUMNS_TIMEOUT`, and returns `ColumnsResponse{slug, columns:[{name, type|None}], columns_source: "prepare"|"declared"|"unavailable", warnings}`. It SKIPS prepare when the stored query still has unresolved non-reserved placeholders, and falls back to `attributes["columns"]` (names only, `type: None`). So column NAMES are usually obtainable, TYPES only when the provider can prepare the statement (pg), and nothing is persisted or cached. `describe_list` is the direct precedent for an OData service document: program predicate SQL pre-filter + `filter_visible(..., "slug:list", fallback "slug:execute")`, capped at `QS_DESCRIBE_MAX_SCAN`.

## Citations

- path: `querysource/handlers/describe.py`
  lines: 65-78
  symbol: `ColumnInfo / ColumnsResponse`
  excerpt: |
    class ColumnInfo(BaseModel):
        """One output column; ``type`` is None when not introspectable."""
    
        name: str
        type: str | None = None
    
    
    class ColumnsResponse(BaseModel):
        """Response of GET .../queries/{slug}/columns."""
    
    # (excerpt = lines 65-74)

- path: `querysource/handlers/describe.py`
  lines: 86-92
  symbol: `QueryDescribe._principal`
  excerpt: |
        async def _principal(self, request: web.Request) -> Principal:
            """Resolve the caller; raise ``web.HTTPUnauthorized`` when there is none (AC4)."""
            session = await self._get_user_session(request)
            principal = await resolve_principal(request, session)
            if principal.kind is PrincipalKind.NONE:
                raise web.HTTPUnauthorized()
            return principal

- path: `querysource/handlers/describe.py`
  lines: 94-102
  symbol: `QueryDescribe._store`
  excerpt: |
        async def _store(self, request: web.Request) -> DescribeStore:
            """Legacy store, or the FEAT-147 tenant store when the route carries {tenant}."""
            tenant_param = request.match_info.get("tenant")
            if tenant_param is None:
                return legacy_store()
            store = await tenant_store(request, tenant_param)
            if store is None:
                raise web.HTTPNotFound()
            return store

- path: `querysource/handlers/describe.py`
  lines: 104-154
  symbol: `QueryDescribe._load_visible`
  excerpt: |
                # Check access. Tenant stores use a detached evaluator (cleared
                # decision cache) so a cached decision for one tenant's slug can
                # never leak into another tenant's identically-named slug.
                if not await can_access(
                    request, principal, slug, "slug:describe", _execute_fallback(),
                    detached=not store.has_program_slug,
                ):
                    raise web.HTTPNotFound()
    
                return model
    # (excerpt = lines 145-154)

- path: `querysource/handlers/describe.py`
  lines: 156-283
  symbol: `QueryDescribe.describe_list`
  excerpt: |
            # Filter visible slugs
            slugs = [r["query_slug"] for r in rows]
            # Tenant stores use a detached evaluator — see the comment in
            # _load_visible for why this matters.
            allowed = await filter_visible(
                request, principal, slugs, "slug:list", _execute_fallback(),
                detached=not store.has_program_slug,
            )
            allowed_set = set(allowed)
            visible = [r for r in rows if r["query_slug"] in allowed_set]
    # (excerpt = lines 242-251)

- path: `querysource/handlers/describe.py`
  lines: 299-359
  symbol: `QueryDescribe.columns`
  excerpt: |
            qs = QS(slug=slug, conditions=conditions, request=request, tenant=store.tenant)
            try:
                # Bounded like the describe_columns() call below: an unreachable
                # datasource must degrade to columns_source="unavailable" within
                # QS_DESCRIBE_COLUMNS_TIMEOUT, never hang the request indefinitely.
                await asyncio.wait_for(qs.build_provider(), QS_DESCRIBE_COLUMNS_TIMEOUT)
                provider = qs.get_source()
                query_str = str(provider.get_query() or "")
                names, _ = extract_placeholders(query_str)
                unresolved = [n for n in (names or []) if n not in RESERVED_PLACEHOLDERS]
    # (excerpt = lines 315-324)

- path: `querysource/handlers/describe.py`
  lines: 325-334
  symbol: `QueryDescribe.columns (prepare)`
  excerpt: |
                if unresolved:
                    warnings.append(f"prepare_skipped: unresolved placeholders {sorted(unresolved)}")
                else:
                    try:
                        cols = await asyncio.wait_for(provider.describe_columns(), QS_DESCRIBE_COLUMNS_TIMEOUT)
                        if cols:
                            columns = cols
                            source = "prepare"
                    except (ParserError, ProviderError, DriverError, asyncio.TimeoutError) as err:
                        warnings.append(f"prepare_failed: {type(err).__name__}")

- path: `querysource/handlers/describe.py`
  lines: 349-355
  symbol: `QueryDescribe.columns (declared fallback)`
  excerpt: |
            if source != "prepare":
                definition = provider.get_definition() if provider is not None else model
                attrs = (definition.get("attributes") if isinstance(definition, dict) else getattr(definition, "attributes", None)) or {}
                declared = attrs.get("columns") or []
                if declared:
                    columns = [{"name": str(c), "type": None} for c in declared]
                    source = "declared"

- path: `querysource/handlers/describe.py`
  lines: 49-49
  symbol: `SLUG_PATTERN`
  excerpt: |
    SLUG_PATTERN = r"[A-Za-z0-9_.\-:]{1,255}"

## Notes

- Answer to brief task 3: there is NO stored column/type metadata per slug. Options grounded in code: (a) reuse `provider.describe_columns()` (typed for pg, see FC-038) and cache it; (b) declare columns on the definition (`attributes.columns` today is names only; `QueryModel.columns_definition` is a `List[str]` for multi-queries, FC-020); (c) infer from a limited execution (`querylimit`).
- Unresolved placeholders block prepare ("prepare_skipped: unresolved placeholders") — slugs with mandatory parameters cannot produce a `$metadata` entity type without default values (ties to brief research question 7: function imports).
- `describe_list` returns 204 when nothing is visible and 401 when there is no principal (`_principal`) — the only QS handler family that answers 401 instead of 404.
- Visibility is evaluated AFTER a scan capped at `QS_DESCRIBE_MAX_SCAN` (default 10000) rows with an `X-Truncated` header; a service document built the same way inherits that cap.
