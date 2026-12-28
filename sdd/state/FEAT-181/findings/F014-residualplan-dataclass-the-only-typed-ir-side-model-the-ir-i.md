---
id: F014
query_id: "Q026"
type: read
intent: "IR plan model (dataclasses for filter leaves, sort, paging)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-014]
---

# F014 — ResidualPlan dataclass (the only typed IR-side model; the IR itself is a plain dict)

## Summary

`querysource/qsurl/plan.py` (34 lines) defines only `ResidualPlan` (frozen dataclass): `filter: dict|None`, `sort: tuple[(column, descending)]`, `project: tuple[str]`, `distinct: bool`, `offset: int|None`, `limit: int|None`, `rename: tuple[(column, alias)]`, plus `is_empty()`. There are NO dataclasses for filter leaves / sort / paging: the IR is an untyped `dict` (keys `slug, fields, filter, sort, limit, offset, distinct, requires`, see FC-035 / FC-016).

## Citations

- path: `querysource/qsurl/plan.py`
  lines: 7-22
  symbol: `ResidualPlan`
  excerpt: |
    @dataclass(frozen=True)
    class ResidualPlan:
        """Work left for the residual stage.
    
        Applied by ``querysource.qsurl.residual.apply`` in the fixed order
        filter -> sort -> project -> distinct -> offset -> limit -> rename.
    
        Attributes:
            filter: IR filter node or leaf still to evaluate, or None.
            sort: ``(column, descending)`` pairs.
    # (excerpt = lines 7-16)

- path: `querysource/qsurl/plan.py`
  lines: 24-34
  symbol: `ResidualPlan fields / is_empty`
  excerpt: |
        filter: dict | None = None
        sort: tuple[tuple[str, bool], ...] = ()
        project: tuple[str, ...] = ()
        distinct: bool = False
        offset: int | None = None
        limit: int | None = None
        rename: tuple[tuple[str, str], ...] = ()
    
        def is_empty(self) -> bool:
            """Return True when every field is at its default (nothing to apply)."""
    # ... (excerpt = lines 24-33)

## Notes

- An OData compiler therefore targets a dict contract documented in `docs/QSURL.md` and enforced by the parity corpus `tests/qsurl/corpus.json`, not a typed model.
