---
id: FW-002
query_id: Q002
type: wiki_page
lane: wiki
intent: "qsurl handler as the precedent for a URL front-end compiling to the IR (brief §3)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-002 — QSUrlService is the template for a second URL front-end over the IR

## Summary

`QSUrlService` (querysource/handlers/qsurl.py, FEAT-152) serves `GET /api/v1/services/qsurl/{path:.*}` and is the direct precedent for OData: `parse(source)` → IR dict → `_enforce_slug_execute` → `_output_args` → `resolve_capabilities` (lazy probe `QS`) → `translate.split(ir, caps, residual_scan=scan)` → `conditions = {**options, **params, **pushdown}` → `get_source(..., residual=plan)` → `build_provider()` → PBAC `datasource:use`/`driver:use` → `DataOutput`. Errors of the dialect are `QSUrlError` answered as 400 with `detail=err.to_dict()`. `_enforce_slug_execute` and `_output_args` are documented as verbatim copies of service.py:200-225 and 227-289 — i.e. the gate logic is duplicated, not shared, so an OData handler would be a third copy unless it is factored out. The spec (sdd/specs/qsurl-parser.spec.md) fixes that the IR never contains dialect fragments (G1), that the translation emits the existing parser `conditions` dict (G5), and that the URL is percent-decoded exactly once (G9).

## Citations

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
  lines: 27-159
  symbol: `QSUrlService.query`
  wiki_page_id: `querysource::file:querysource/handlers/qsurl.py`
  excerpt: |
    if query := await self.get_source(
        request, slug, conditions, driver=args, tenant=tenant,
        definition=request.get('qs_definition'), residual=plan,
    ):

- path: `querysource/handlers/qsurl.py`
  lines: 264-287
  symbol: `QSUrlService.resolve_capabilities`
  wiki_page_id: `querysource::sym:querysource/handlers/qsurl.py#QSUrlService.resolve_capabilities`
  excerpt: |
    probe = QS(slug=slug, conditions={}, request=request, tenant=tenant,
               definition=request.get("qs_definition"), lazy=True)
    try:
        await probe.build_provider()
        return probe._qs.capabilities, probe._qs.residual_scan

- path: `querysource/handlers/qsurl.py`
  lines: 170-196
  symbol: `QSUrlService._enforce_slug_execute`
  wiki_page_id: `querysource::sym:querysource/handlers/qsurl.py#QSUrlService._enforce_slug_execute`
  excerpt: |
    """PBAC slug:execute, tenant-aware — verbatim logic of service.py:200-225."""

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

## Notes

- Design memory `querysource::mem-c2a082fcd149` (decision, FEAT-152): the residual stage evaluates IR leaves with vectorised pandas calls, never via `build_condition` eval strings, because `types/dt/filters.py:82-91` interpolates raw values into eval expressions and URL literals are attacker-controlled; PostgreSQL text-match pushdown uses a dict operator `{col: {'ILIKE': pattern}}`. An OData `$filter` compiler inherits both constraints by targeting the same IR.
- The qsurl handler does NOT catch `UserFilterDenied` in its `build_provider` block (service.py does) — worth checking before copying.
- qsurl spec Non-Goals: navigation (`a.b.c`), aggregates/`:group`, computed fields and function whitelists answer 400 `unsupported` in phase 1 → OData `$expand`, `$apply` and most `$filter` functions have no IR target today.
- [cross-lane: type=read, intent=confirm whether UserFilterDenied is handled on the qsurl path (querysource/handlers/qsurl.py L60-90) and whether QS applies user filters when residual is set]
