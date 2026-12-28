---
id: FC-003
query_id: Q021
type: read
intent: "Slug execution handler: conditions merge, format negotiation, auth gates."
executed_at: 2026-12-27T23:40:00Z
duration_ms: 400
parent_id: null
depth: 0
---

# FC-003 — QueryService.query: slug[:format] -> PBAC slug:execute -> format negotiation -> conditions = {**body, **querystring} -> QS -> DataOutput

## Summary

`QueryService.query` (`querysource/handlers/service.py` L148-444). It reads query-string params + JSON body, splits `slug:format`, enforces PBAC `slug:execute` (tenant-aware via `request['qs_tenant']` + `app['qs_tenant_registry']`, else legacy `_enforce_pbac`), negotiates output (`queryformat` param, `:format` suffix, `Content-Type`/`Accept` header), then builds `conditions = {**options, **params}` — an untyped dict where `fields`, `filter`, `ordering`, `_limit`/`_offset`, grouping and stored-query placeholders all travel together — and hands it to `QS(slug, conditions, request, tenant, definition)`. There is no slug->columns resolution here: the stored definition is loaded inside `QS.build_provider()`. `UserFilterDenied` (FEAT-184 server-side user filter) maps to a generic 403 `access_denied`.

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

## Notes

- The qsurl handler copies this flow and adds parse/split/residual (FC-004); it does NOT have the `UserFilterDenied -> 403` branch — verify how a user-filter denial surfaces through `QSUrlService` before cloning it for OData.
- Auth is not a decorator on this handler: authentication is the navigator-auth middleware, authorization is `_enforce_pbac` / `_enforce_owned_slug` (deny = HTTP 404, see FC-018 / FC-012).
- Other `QueryService` methods: `get_columns` L446-546 (HEAD), `columns` L548-681 (PATCH), `test_slug` L683-831 (dry-run), `clean_cache` L833-871 (wiki outline; bodies not read).
