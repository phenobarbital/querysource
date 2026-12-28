---
id: FW-001
query_id: Q001
type: wiki_page
lane: wiki
intent: "Slug HTTP handler: how /api/v2/services/queries/{slug} resolves slug → QS → conditions (brief §5.1)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-001 — QueryService.query: slug → PBAC → conditions → QS → DataOutput

## Summary

`QueryService.query` (querysource/handlers/service.py L148-444) is the slug executor. It splits an optional `slug:format` suffix, enforces PBAC `slug:execute` BEFORE any DB work (three branches: direct-driver route → `driver:query`; tenant registry present → `QueryIdentity(store, slug)` + `_enforce_owned_slug`; otherwise `_enforce_pbac(ResourceType.SLUG, slug)`), builds `conditions = {**options(JSON body), **params(query string)}`, calls `self.get_source(request, slug, conditions, driver=args, tenant=tenant, definition=request.get('qs_definition'))`, then `query.build_provider()`, then post-resolution PBAC `datasource:use` and `driver:use`, and finally `DataOutput(request, query=query, ctype=queryformat, slug=slug, **output_args).response()`. Format negotiation is `queryformat` param / `slug:fmt` suffix / `self.format(request, params, _format)`, falling back to `mime_supported[query.accepts()]`. A sibling `get_columns` (L446-546) returns the columns of a named query. An OData handler must reproduce exactly this gate order (slug:execute → build_provider → datasource:use / driver:use) and the error mapping (UserFilterDenied → 403 `access_denied`, SlugNotFound → 400, TenantError → `err.code`).

## Citations

- path: `querysource/handlers/service.py`
  lines: 148-444
  symbol: `QueryService.query`
  wiki_page_id: `querysource::sym:querysource/handlers/service.py#QueryService.query`
  excerpt: |
    tenant = request.get('qs_tenant')
    registry = request.app.get("qs_tenant_registry")
    ...
    elif registry is not None:
        store = registry.resolve(tenant)
        identity = QueryIdentity(store=store, slug=slug)
        await self._enforce_owned_slug(request, identity=identity, action="slug:execute")
    else:
        await self._enforce_pbac(request, resource_type=ResourceType.SLUG,
            resource_name=slug, action="slug:execute")

- path: `querysource/handlers/service.py`
  lines: 148-444
  symbol: `QueryService.query`
  wiki_page_id: `querysource::file:querysource/handlers/service.py`
  excerpt: |
    conditions = {**options, **params}
    ...
    if query := await self.get_source(
        request, slug, conditions, driver=args, tenant=tenant,
        definition=request.get('qs_definition'),
    ):
        await query.build_provider()
        ...
        output = DataOutput(request, query=query, ctype=queryformat, slug=slug, **output_args)
        return await output.response()

- path: `querysource/handlers/service.py`
  lines: 148-444
  symbol: `QueryService.query`
  wiki_page_id: `querysource::file:querysource/handlers/service.py`
  excerpt: |
    except UserFilterDenied as err:
        # FEAT-184: generic 403, never naming the rule that failed.
        raise self.Error(message=str(err), exception=err, code=403,
            detail={"code": "access_denied"}) from err
    except SlugNotFound as err:
        raise self.Error(message=f"Slug Not Found: {slug}", exception=err, code=400) from err
    except TenantError as err:
        raise self.Error(message=str(err), exception=err, code=err.code) from err

- path: `querysource/handlers/service.py`
  lines: 446-546
  symbol: `QueryService.get_columns`
  wiki_page_id: `querysource::sym:querysource/handlers/service.py#QueryService.get_columns`
  excerpt: |
    async def get_columns(self, request):
        """
        Return the columns associated to a Named Query.
        """

- path: `tests/handlers/test_queryservice_pbac_smoke.py`
  wiki_page_id: `querysource::file:tests/handlers/test_queryservice_pbac_smoke.py`
  excerpt: |
    (related ← references querysource/handlers/service.py)

- path: `tests/handlers/test_queryservice_definition_forwarding.py`
  wiki_page_id: `querysource::file:tests/handlers/test_queryservice_definition_forwarding.py`
  excerpt: |
    (related ← references querysource/handlers/service.py)

## Notes

- The class outline also lists `run_queries`, `run_query` (raw SQL, gated by `raw_query:execute` + `driver:use`, FEAT-182), `columns`, `test_slug`, `clean_cache`.
- `request['qs_tenant']` / `request['qs_definition']` are stashed by `TenantQueryHandler` (querysource/handlers/tenant.py) before delegating; legacy v2/v3 callers never set them.
- The wiki page content is truncated; the body between L290-444 was read from the page text, exact inner line numbers were not confirmed.
- [cross-lane: type=grep, intent=route table: which URL patterns map to QueryService.query / TenantQueryHandler.service_query in querysource/services.py, and where an /odata/ family would be mounted]
