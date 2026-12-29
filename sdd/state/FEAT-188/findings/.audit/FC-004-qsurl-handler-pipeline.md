---
id: FC-004
query_id: Q022
type: read
intent: "qsurl handler: full pipeline URL → IR → split → QS → residual → output."
executed_at: 2026-12-27T23:40:00Z
duration_ms: 400
parent_id: null
depth: 0
---

# FC-004 — QSUrlService.query: URL -> IR -> split -> QS(residual) -> DataOutput

## Summary

`QSUrlService(AbstractHandler)` (287 lines) is the exact precedent for a URL front-end. Order in `query()`: `parse(source)` -> `ir["slug"]` -> `request.get("qs_tenant")` -> `_enforce_slug_execute` (PBAC slug:execute, tenant-aware) -> `_output_args` (queryformat + writer kwargs) -> `resolve_capabilities` (lazy probe `QS`, reads `probe._qs.capabilities` / `.residual_scan`) -> `split(ir, caps, residual_scan=scan)` -> `conditions = {**options, **params, **pushdown}` -> `self.get_source(..., definition=request.get('qs_definition'), residual=plan)` -> `query.build_provider()` -> PBAC `datasource:use` + `driver:use` -> `DataOutput(request, query=query, ctype=queryformat, slug=slug, **output_args).response()`. Front-end errors (`QSUrlError`) become HTTP 400 with a client-safe `detail`. An OData handler can reuse every step after `parse` if it emits the same IR dict.

## Citations

- path: `querysource/handlers/qsurl.py`
  lines: 44-53
  symbol: `QSUrlService.query`
  excerpt: |
            try:
                source = self._source(args.pop("path", ""), params.pop("q", None))
                ir = parse(source)
                slug = ir["slug"]
                tenant = request.get("qs_tenant")
                await self._enforce_slug_execute(request, slug, tenant)
                queryformat, output_args = self._output_args(request, params, options)
                caps, scan = await self.resolve_capabilities(request, slug, tenant)
                pushdown, plan = split(ir, caps, residual_scan=scan)
                conditions = {**options, **params, **pushdown}

- path: `querysource/handlers/qsurl.py`
  lines: 57-62
  symbol: `QSUrlService.query`
  excerpt: |
                if query := await self.get_source(
                    request, slug, conditions, driver=args, tenant=tenant,
                    definition=request.get('qs_definition'), residual=plan,
                ):
                    try:
                        await query.build_provider()

- path: `querysource/handlers/qsurl.py`
  lines: 101-112
  symbol: `QSUrlService.query`
  excerpt: |
                    await self._enforce_pbac(
                        request,
                        resource_type=ResourceType.DATASOURCE,
                        resource_name=_ds_name,
                        action="datasource:use",
                    )
                    await self._enforce_pbac(
                        request,
                        resource_type=ResourceType.DRIVER,
                        resource_name=_drv_name,
    # ... (excerpt = lines 101-110)

- path: `querysource/handlers/qsurl.py`
  lines: 113-124
  symbol: `QSUrlService.query`
  excerpt: |
                    try:
                        output = DataOutput(
                            request,
                            query=query,
                            ctype=queryformat,
                            slug=slug,
                            **output_args
                        )
                        return await output.response()
    # (excerpt = lines 116-124)

- path: `querysource/handlers/qsurl.py`
  lines: 146-149
  symbol: `QSUrlService.query`
  excerpt: |
            except QSUrlError as err:
                raise self.Error(message=err.message, exception=err, code=400, detail=err.to_dict()) from err
            except web.HTTPException:
                raise

- path: `querysource/handlers/qsurl.py`
  lines: 170-196
  symbol: `QSUrlService._enforce_slug_execute`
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
    # (excerpt = lines 184-193)

- path: `querysource/handlers/qsurl.py`
  lines: 264-287
  symbol: `QSUrlService.resolve_capabilities`
  excerpt: |
        async def resolve_capabilities(self, request: web.Request, slug: str, tenant: str | None) -> tuple[frozenset[str], bool]:
            """Resolve (capabilities, residual_scan) of the provider that will execute ``slug`` via a lazy probe QS."""
            probe = QS(slug=slug, conditions={}, request=request, tenant=tenant,
                       definition=request.get("qs_definition"), lazy=True)
            try:
                await probe.build_provider()
                return probe._qs.capabilities, probe._qs.residual_scan  # pylint: disable=protected-access
    # (excerpt = lines 264-270)

- path: `querysource/handlers/qsurl.py`
  lines: 161-168
  symbol: `QSUrlService._source`
  excerpt: |
        @staticmethod
        def _source(path: str, q: str | None) -> str:
            """Return the qsurl source; never re-decodes (aiohttp decoded once)."""
            if q is None:
                return path
            if not _BARE_SLUG.match(path):
                raise QSUrlError("parse", "with ?q= the path must be a bare slug; q carries everything after it")
            return f"{path}{q}"

## Notes

- The capability probe builds a second lazy `QS` per request (`build_provider()` twice per call) — a cost an OData handler inherits unless capabilities are cached per slug.
- `_enforce_slug_execute` and `_output_args` are documented in-code as verbatim copies of `querysource/handlers/service.py` logic (duplication; a third copy for OData would be a DRY smell — candidate to extract into `AbstractHandler`).
- User query params and JSON body are merged into `conditions` BEFORE the pushdown dict, so pushdown keys win (`{**options, **params, **pushdown}`). For OData the `$`-prefixed system options must be popped from `params` first or they leak into conditions.
- Route: `/api/v1/services/qsurl/{path:.*}` (see FC-002).
