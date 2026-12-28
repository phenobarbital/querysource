---
id: F003
query_id: "Q021, Q001"
type: read
intent: "Slug execution handler: conditions merge, format negotiation, auth gates."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-003, FW-001]
---

# F003 — QueryService.query: slug[:format] -> PBAC slug:execute -> format negotiation -> conditions = {**body, **querystring} -> QS -> DataOutput

## Summary

**[FC-003]** `QueryService.query` (`querysource/handlers/service.py` L148-444). It reads query-string params + JSON body, splits `slug:format`, enforces PBAC `slug:execute` (tenant-aware via `request['qs_tenant']` + `app['qs_tenant_registry']`, else legacy `_enforce_pbac`), negotiates output (`queryformat` param, `:format` suffix, `Content-Type`/`Accept` header), then builds `conditions = {**options, **params}` — an untyped dict where `fields`, `filter`, `ordering`, `_limit`/`_offset`, grouping and stored-query placeholders all travel together — and hands it to `QS(slug, conditions, request, tenant, definition)`. There is no slug->columns resolution here: the stored definition is loaded inside `QS.build_provider()`. `UserFilterDenied` (FEAT-184 server-side user filter) maps to a generic 403 `access_denied`.

**[FW-001]** `QueryService.query` (querysource/handlers/service.py L148-444) is the slug executor. It splits an optional `slug:format` suffix, enforces PBAC `slug:execute` BEFORE any DB work (three branches: direct-driver route → `driver:query`; tenant registry present → `QueryIdentity(store, slug)` + `_enforce_owned_slug`; otherwise `_enforce_pbac(ResourceType.SLUG, slug)`), builds `conditions = {**options(JSON body), **params(query string)}`, calls `self.get_source(request, slug, conditions, driver=args, tenant=tenant, definition=request.get('qs_definition'))`, then `query.build_provider()`, then post-resolution PBAC `datasource:use` and `driver:use`, and finally `DataOutput(request, query=query, ctype=queryformat, slug=slug, **output_args).response()`. Format negotiation is `queryformat` param / `slug:fmt` suffix / `self.format(request, params, _format)`, falling back to `mime_supported[query.accepts()]`. A sibling `get_columns` (L446-546) returns the columns of a named query. An OData handler must reproduce exactly this gate order (slug:execute → build_provider → datasource:use / driver:use) and the error mapping (UserFilterDenied → 403 `access_denied`, SlugNotFound → 400, TenantError → `err.code`).

## Citations

- path: `querysource/handlers/service.py`
  lines: 177-194
  symbol: `QueryService.query (slug[:format] parsing)`
  excerpt: |
            try:
                slug: str = args['slug']
                try:
                    slug, _format = slug.split(':')
                except ValueError:
                    pass
                del args['slug']
            except KeyError:
                slug: str = None
    # (excerpt = lines 186-194)

- path: `querysource/handlers/service.py`
  lines: 214-250
  symbol: `QueryService.query (PBAC slug:execute)`
  excerpt: |
                identity = QueryIdentity(store=store, slug=slug)
                await self._enforce_owned_slug(
                    request,
                    identity=identity,
                    action="slug:execute",
                )
            else:
                await self._enforce_pbac(
                    request,
                    resource_type=ResourceType.SLUG,
    # (excerpt = lines 238-247)

- path: `querysource/handlers/service.py`
  lines: 252-271
  symbol: `QueryService.query (format negotiation)`
  excerpt: |
            try:
                _format = params['queryformat']
                del params['queryformat']
            except KeyError:
                pass
            # extracting params from FORMAT:
            try:
                _format, tpl = _format.split('=')
            except (AttributeError, ValueError):
                tpl = None
    # (excerpt = lines 252-261)

- path: `querysource/handlers/service.py`
  lines: 317-332
  symbol: `QueryService.query (conditions merge -> get_source)`
  excerpt: |
            conditions = {**options, **params}
    # (excerpt = lines 320-320)

- path: `querysource/handlers/service.py`
  lines: 329-342
  symbol: `QueryService.query (build_provider, UserFilterDenied -> 403)`
  excerpt: |
                    try:
                        await query.build_provider()
                    except UserFilterDenied as err:
                        # FEAT-184: generic 403, never naming the rule that failed.
                        raise self.Error(
                            message=str(err),
                            exception=err,
                            code=403,
                            detail={"code": "access_denied"},
                        ) from err
    # (excerpt = lines 333-342)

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

**[FC-003]** - The qsurl handler copies this flow and adds parse/split/residual (FC-004); it does NOT have the `UserFilterDenied -> 403` branch — verify how a user-filter denial surfaces through `QSUrlService` before cloning it for OData.
- Auth is not a decorator on this handler: authentication is the navigator-auth middleware, authorization is `_enforce_pbac` / `_enforce_owned_slug` (deny = HTTP 404, see FC-018 / FC-012).
- Other `QueryService` methods: `get_columns` L446-546 (HEAD), `columns` L548-681 (PATCH), `test_slug` L683-831 (dry-run), `clean_cache` L833-871 (wiki outline; bodies not read).

**[FW-001]** - The class outline also lists `run_queries`, `run_query` (raw SQL, gated by `raw_query:execute` + `driver:use`, FEAT-182), `columns`, `test_slug`, `clean_cache`.
- `request['qs_tenant']` / `request['qs_definition']` are stashed by `TenantQueryHandler` (querysource/handlers/tenant.py) before delegating; legacy v2/v3 callers never set them.
- The wiki page content is truncated; the body between L290-444 was read from the page text, exact inner line numbers were not confirmed.
- [cross-lane: type=grep, intent=route table: which URL patterns map to QueryService.query / TenantQueryHandler.service_query in querysource/services.py, and where an /odata/ family would be mounted]
