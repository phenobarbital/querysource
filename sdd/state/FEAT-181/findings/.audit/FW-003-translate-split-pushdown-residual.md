---
id: FW-003
query_id: Q003
type: wiki_page
lane: wiki
intent: "IR split into pushdown conditions + in-memory ResidualPlan (brief §5.4/5.5)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-003 — translate.split: IR → parser conditions + ResidualPlan

## Summary

`split(ir, capabilities, *, residual_scan=True) -> tuple[dict, ResidualPlan]` (querysource/qsurl/translate.py L136-303) is the single seam an OData front-end would target: it takes the IR dict plus the executing provider's `capabilities` frozenset and returns the parser `conditions` (only keys `fields`, `filter`, `ordering`, `_limit`, `_offset`) and the in-memory `ResidualPlan`. It re-validates every identifier (`_check_identifier`) for fields, aliases, sort and filter columns, rejects capabilities in `caps.UNSUPPORTED_PHASE1` with `QSUrlError("unsupported")`, and delegates the filter to `_split_filter` (L76-103, "duplicate keys stay residual"). It raises `QSUrlError` kinds `unsupported`, `lower` (bad identifier) and `cost` (residual-only filter with `residual_scan=False`). The IR shape it reads is `ir["requires"]`, `ir["fields"]` (str or `{column, alias}`), `ir["sort"]` (`[{column,...}]`), `ir["filter"]`.

## Citations

- path: `querysource/qsurl/translate.py`
  lines: 136-303
  symbol: `split`
  wiki_page_id: `querysource::sym:querysource/qsurl/translate.py#split`
  excerpt: |
    def split(ir: dict, capabilities: frozenset[str], *, residual_scan: bool = True) -> tuple[dict, ResidualPlan]:
        """Split the IR into the parser ``conditions`` dict and the in-memory ResidualPlan.
        Returns:
            ``(conditions, plan)``; ``conditions`` only uses ``fields``, ``filter``,
            ``ordering``, ``_limit``, ``_offset``.
        Raises:
            QSUrlError: kind "unsupported" (functions/navigation), "lower" (bad identifier),
                or "cost" (residual-only filter with ``residual_scan=False``).

- path: `querysource/qsurl/translate.py`
  lines: 136-303
  symbol: `split`
  wiki_page_id: `querysource::sym:querysource/qsurl/translate.py#split`
  excerpt: |
    needed = set(ir.get("requires", []))
    for cap in caps.ALL:
        if cap in needed and cap in caps.UNSUPPORTED_PHASE1:
            raise QSUrlError("unsupported", f"capability `{cap}` is not supported by any provider in this release")
    ...
    pushed_filter, residual_filter = _split_filter(ir.get("filter"), capabilities)

- path: `querysource/qsurl/translate.py`
  lines: 76-103
  symbol: `_split_filter`
  wiki_page_id: `querysource::sym:querysource/qsurl/translate.py#_split_filter`
  excerpt: |
    Return ``(pushed_filter, residual_filter)`` per rule 3 (duplicate keys stay residual).

- path: `sdd/tasks/completed/TASK-771-qsurl-translate-split.md`
  wiki_page_id: `querysource::file:sdd/tasks/completed/TASK-771-qsurl-translate-split.md`
  score: 0.41
  excerpt: |
    TASK-771: IR → pushdown `conditions` + `ResidualPlan` (`translate.split`)

- path: `tests/qsurl/test_translate.py`
  symbol: `test_cost_residual_only_without_scan`
  wiki_page_id: `querysource::sym:tests/qsurl/test_translate.py#test_cost_residual_only_without_scan`
  score: 0.8
  excerpt: |
    (test of the residual-only cost rejection)

## Notes

- The symbol page excerpt is cut after the filter rule; sort/limit/offset handling (L190-303) was not visible in the wiki page.
- Brief §5.4 ("does the executor accept a filter tree and/or/not?"): the IR carries a filter tree, but the wiki excerpt does not show how `and`/`or`/`not` nodes are lowered into the flat parser `filter` dict vs. kept residual — that is in `_split_filter`.
- [cross-lane: type=read, intent=querysource/qsurl/translate.py L76-135 and L190-303: exact pushdown rules for or/not nodes, sort, limit/offset when a residual filter exists]
