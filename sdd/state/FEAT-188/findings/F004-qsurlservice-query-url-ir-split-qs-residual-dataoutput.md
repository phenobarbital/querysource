---
id: F004
query_id: "Q022, Q002, Q004"
type: read
intent: "qsurl handler: full pipeline URL → IR → split → QS → residual → output."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-004, FW-002, FW-004]
---

# F004 — QSUrlService.query: URL -> IR -> split -> QS(residual) -> DataOutput

## Summary

**[FC-004]** `QSUrlService(AbstractHandler)` (287 lines) is the exact precedent for a URL front-end. Order in `query()`: `parse(source)` -> `ir["slug"]` -> `request.get("qs_tenant")` -> `_enforce_slug_execute` (PBAC slug:execute, tenant-aware) -> `_output_args` (queryformat + writer kwargs) -> `resolve_capabilities` (lazy probe `QS`, reads `probe._qs.capabilities` / `.residual_scan`) -> `split(ir, caps, residual_scan=scan)` -> `conditions = {**options, **params, **pushdown}` -> `self.get_source(..., definition=request.get('qs_definition'), residual=plan)` -> `query.build_provider()` -> PBAC `datasource:use` + `driver:use` -> `DataOutput(request, query=query, ctype=queryformat, slug=slug, **output_args).response()`. Front-end errors (`QSUrlError`) become HTTP 400 with a client-safe `detail`. An OData handler can reuse every step after `parse` if it emits the same IR dict.

**[FW-002]** `QSUrlService` (querysource/handlers/qsurl.py, FEAT-152) serves `GET /api/v1/services/qsurl/{path:.*}` and is the direct precedent for OData: `parse(source)` → IR dict → `_enforce_slug_execute` → `_output_args` → `resolve_capabilities` (lazy probe `QS`) → `translate.split(ir, caps, residual_scan=scan)` → `conditions = {**options, **params, **pushdown}` → `get_source(..., residual=plan)` → `build_provider()` → PBAC `datasource:use`/`driver:use` → `DataOutput`. Errors of the dialect are `QSUrlError` answered as 400 with `detail=err.to_dict()`. `_enforce_slug_execute` and `_output_args` are documented as verbatim copies of service.py:200-225 and 227-289 — i.e. the gate logic is duplicated, not shared, so an OData handler would be a third copy unless it is factored out. The spec (sdd/specs/qsurl-parser.spec.md) fixes that the IR never contains dialect fragments (G1), that the translation emits the existing parser `conditions` dict (G5), and that the URL is percent-decoded exactly once (G9).

**[FW-004]** `wikitoolkit related` on the qsurl handler file returns 6 `defines` edges (the class and its 5 methods), one inbound `references` edge from `tests/handlers/test_qsurl_service.py`, and the `contains` edge from `querysource/handlers/`. The graph carries no import edges to `querysource/qsurl/translate.py`, `capabilities.py`, `residual.py` or `plan.py`; those modules were reached through `wiki query` instead (see Notes). Test coverage of the precedent lives in tests/handlers/test_qsurl_service.py, tests/qsurl/ (17 entries) and tests/e2e/test_qsurl_dry_run.py.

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

- path: `querysource/handlers/qsurl.py`
  lines: 27-159
  symbol: `QSUrlService.query`
  wiki_page_id: `querysource::sym:querysource/handlers/qsurl.py#QSUrlService.query`
  excerpt: |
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
  lines: 198-262
  symbol: `QSUrlService._output_args`
  wiki_page_id: `querysource::sym:querysource/handlers/qsurl.py#QSUrlService._output_args`
  excerpt: |
    """queryformat + DataOutput kwargs — verbatim logic of service.py:227-289 (pops its keys from params/options)."""

- path: `querysource/handlers/qsurl.py`
  lines: 162-168
  symbol: `QSUrlService._source`
  wiki_page_id: `querysource::sym:querysource/handlers/qsurl.py#QSUrlService._source`
  excerpt: |
    if not _BARE_SLUG.match(path):
        raise QSUrlError("parse", "with ?q= the path must be a bare slug; q carries everything after it")

- path: `sdd/specs/qsurl-parser.spec.md`
  wiki_page_id: `querysource::file:sdd/specs/qsurl-parser.spec.md`
  excerpt: |
    - **G1 — Engine-agnostic by contract**: the IR never contains dialect
      fragments; agnosticism is delivered by *partial pushdown*.
    - **G5 — Existing pushdown convention is the target**: the translation
      layer emits the `conditions` dict `AbstractParser` already consumes
      (`fields`, `filter`, `ordering`, `_limit`, `_offset`;
      `querysource/parsers/abstract.pyx:199-301`).
    - **G8 — PBAC**: the new route runs the same `slug:execute` enforcement as
      `QueryService.query`
    - **G9 — Security**: the URL is percent-decoded exactly once by the handler

- path: `querysource/qsurl/__init__.py`
  lines: 49-66
  symbol: `parse`
  wiki_page_id: `querysource::sym:querysource/qsurl/__init__.py#parse`
  excerpt: |
    Parse a percent-decoded qsurl string into the IR dict.

- path: `tests/handlers/test_qsurl_service.py`
  wiki_page_id: `querysource::file:tests/handlers/test_qsurl_service.py`
  excerpt: |
    ← (references) tests/handlers/test_qsurl_service.py

- path: `querysource/handlers`
  wiki_page_id: `querysource::dir:querysource/handlers`
  excerpt: |
    ← (contains) querysource/handlers/  — directory overview lists 19 entries

- path: `querysource/qsurl/translate.py`
  wiki_page_id: `querysource::file:querysource/qsurl/translate.py`
  score: 0.04
  excerpt: |
    Split a qsurl IR into pushdown ``conditions`` and an in-memory ``ResidualPlan``.

- path: `tests/e2e/test_qsurl_dry_run.py`
  wiki_page_id: `querysource::file:tests/e2e/test_qsurl_dry_run.py`
  score: 0.46
  excerpt: |
    qsurl end-to-end on the dry-run harness: split -> QS (real dialect parsers, FEAT-152).

- path: `tests/qsurl/test_qs_residual.py`
  wiki_page_id: `querysource::file:tests/qsurl/test_qs_residual.py`
  score: 0.03
  excerpt: |
    QS residual stage: both result paths, cost guard, empty result (spec AC12).

- path: `tests/qsurl/test_parity.py`
  wiki_page_id: `querysource::file:tests/qsurl/test_parity.py`
  score: 0.14
  excerpt: |
    Rust and Lark qsurl back-ends must produce byte-identical IR (spec AC3).

- path: `sdd/tasks/index/qsurl-parser.json`
  wiki_page_id: `querysource::file:sdd/tasks/index/qsurl-parser.json`
  score: 0.72
  excerpt: |
    (task index of FEAT-152 qsurl-parser)

## Notes

**[FC-004]** - The capability probe builds a second lazy `QS` per request (`build_provider()` twice per call) — a cost an OData handler inherits unless capabilities are cached per slug.
- `_enforce_slug_execute` and `_output_args` are documented in-code as verbatim copies of `querysource/handlers/service.py` logic (duplication; a third copy for OData would be a DRY smell — candidate to extract into `AbstractHandler`).
- User query params and JSON body are merged into `conditions` BEFORE the pushdown dict, so pushdown keys win (`{**options, **params, **pushdown}`). For OData the `$`-prefixed system options must be popped from `params` first or they leak into conditions.
- Route: `/api/v1/services/qsurl/{path:.*}` (see FC-002).

**[FW-002]** - Design memory `querysource::mem-c2a082fcd149` (decision, FEAT-152): the residual stage evaluates IR leaves with vectorised pandas calls, never via `build_condition` eval strings, because `types/dt/filters.py:82-91` interpolates raw values into eval expressions and URL literals are attacker-controlled; PostgreSQL text-match pushdown uses a dict operator `{col: {'ILIKE': pattern}}`. An OData `$filter` compiler inherits both constraints by targeting the same IR.
- The qsurl handler does NOT catch `UserFilterDenied` in its `build_provider` block (service.py does) — worth checking before copying.
- qsurl spec Non-Goals: navigation (`a.b.c`), aggregates/`:group`, computed fields and function whitelists answer 400 `unsupported` in phase 1 → OData `$expand`, `$apply` and most `$filter` functions have no IR target today.
- [cross-lane: type=read, intent=confirm whether UserFilterDenied is handled on the qsurl path (querysource/handlers/qsurl.py L60-90) and whether QS applies user filters when residual is set]

**[FW-004]** - Import relations are not modelled as edges for this file, so "related" under-reports; the real neighbours are named in the file's imports: `..qsurl` (`QSUrlError`, `parse`), `..qsurl.translate.split`, `..queries.qs.QS`, `..tenants.QueryIdentity`, `..outputs.DataOutput`, `..types` (`graph_ouputs`, `mime_supported`).
- [cross-lane: type=glob, intent=list querysource/qsurl/*.py and rust/qsurl/ to enumerate IR/plan/capabilities/residual modules]

[citation-check: stale] sdd/tasks/index/qsurl-parser.json — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
