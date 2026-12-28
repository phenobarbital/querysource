---
id: F005
query_id: "Q023"
type: read
intent: "IR → conditions/ResidualPlan translation; filter tree shape (and/or/not)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-005]
---

# F005 — translate.split: IR filter is a tree, but pushdown is a FLAT dict of top-level AND leaves

## Summary

`split(ir, capabilities, *, residual_scan=True) -> (conditions, ResidualPlan)`. The IR filter IS a tree (`{"and":[...]}` / `{"or":[...]}` / `{"not": node}` with leaves `{column, expression, value?, dtype?}`), but the executor's `conditions["filter"]` is a flat `{column: value}` dict: only direct leaf children of a root `and` are pushed (`_split_filter`), one condition per column key; a root `or`, any nested `and/or/not` subtree, a second condition on the same column, `regex`, and any leaf whose capability the provider lacks go to the residual plan. `conditions` only ever uses keys `fields`, `filter`, `ordering`, `_limit`, `_offset`. Limit/offset are pushed only when the filter is fully pushed, there is no distinct, and sort is absent or pushed; otherwise the whole window is residual (so a non-pushable OData `$filter` forces a full provider fetch before `$top`).

## Citations

- path: `querysource/qsurl/translate.py`
  lines: 20-73
  symbol: `_leaf_pushdown`
  excerpt: |
        if expr == "==":
            if isinstance(value, list):
                if caps.IN_LIST not in capabilities:
                    return None
                return col, list(value)
            if caps.FILTER not in capabilities:
                return None
            return col, value
    # (excerpt = lines 30-37)

- path: `querysource/qsurl/translate.py`
  lines: 39-51
  symbol: `_leaf_pushdown`
  excerpt: |
                    return None
                return f"{col}!", list(value)
            if caps.FILTER not in capabilities:
                return None
            return f"{col}!", value
    
        if expr in _CMP:
            if caps.FILTER not in capabilities:
                return None
            return col, {expr: value}
    # (excerpt = lines 42-51)

- path: `querysource/qsurl/translate.py`
  lines: 53-70
  symbol: `_leaf_pushdown`
  excerpt: |
        if expr in _TEXT_OPS:
            if caps.TEXT_MATCH not in capabilities or not isinstance(value, str):
                return None
            try:
                validate_partial_match(col, expr, value, supports_regex=False)
            except ParserError:
                return None  # e.g. contains shorter than 3 chars: evaluated in memory instead
            return col, {expr: value}
    # (excerpt = lines 63-70)

- path: `querysource/qsurl/translate.py`
  lines: 76-103
  symbol: `_split_filter`
  excerpt: |
        if "or" in node:
            # A root `or` (and any `or`/`not` subtree) is never a pushdown candidate:
            # it goes to the residual plan whole, preserving order.
            return {}, node
    
        children = node.get("and", [])
        pushed: dict = {}
        residual: list = []
        for child in children:
            if "expression" in child:
    # (excerpt = lines 80-89)

- path: `querysource/qsurl/translate.py`
  lines: 90-103
  symbol: `_split_filter`
  excerpt: |
                    if key not in pushed:
                        pushed[key] = value
                        continue
                # unpushable leaf, or duplicate pushdown key: stays residual.
                residual.append(child)
            else:
                # a nested and/or/not subtree: never a direct-leaf pushdown candidate.
                residual.append(child)
    
        residual_filter = {"and": residual} if residual else None
    # (excerpt = lines 93-102)

- path: `querysource/qsurl/translate.py`
  lines: 136-151
  symbol: `split`
  excerpt: |
    def split(ir: dict, capabilities: frozenset[str], *, residual_scan: bool = True) -> tuple[dict, ResidualPlan]:
    # (excerpt = lines 136-136)

- path: `querysource/qsurl/translate.py`
  lines: 152-155
  symbol: `split`
  excerpt: |
        needed = set(ir.get("requires", []))
        for cap in caps.ALL:
            if cap in needed and cap in caps.UNSUPPORTED_PHASE1:
                raise QSUrlError("unsupported", f"capability `{cap}` is not supported by any provider in this release")

- path: `querysource/qsurl/translate.py`
  lines: 193-203
  symbol: `split (sort rule 5)`
  excerpt: |
        sort_pushable = (
            caps.SORT in capabilities
            and bool(sort)
            and all(not _is_alias_only(s["column"]) for s in sort)
        )
        if sort and sort_pushable:
            ordering = [
                s["column"] if s.get("order") != "desc" else f"{s['column']} DESC"
                for s in sort
            ]
    # (excerpt = lines 193-202)

- path: `querysource/qsurl/translate.py`
  lines: 213-232
  symbol: `split (window rule 6)`
  excerpt: |
        window_pushable = (
            residual_filter is None
            and not plan_distinct
            and (not sort or sort_pushable)
        )
        plan_limit: int | None = None
        plan_offset: int | None = None
        if window_pushable:
            if limit is not None and caps.LIMIT in capabilities:
                conditions["_limit"] = limit
    # (excerpt = lines 217-226)

- path: `querysource/qsurl/translate.py`
  lines: 272-282
  symbol: `split (projection widening)`
  excerpt: |
            missing = [
                col
                for col in (*_referenced_columns(residual_filter), *(k for k, _ in plan_sort))
                if col not in requested
            ]
            plan_project: tuple[str, ...] = ()
            if missing:
                conditions["fields"] = requested + missing
                plan_project = tuple(requested)
            else:
    # (excerpt = lines 272-281)

- path: `querysource/qsurl/translate.py`
  lines: 296-301
  symbol: `split (cost guard)`
  excerpt: |
        if not residual_scan and plan.filter is not None and not conditions.get("filter"):
            raise QSUrlError(
                "cost",
                "residual-only filter on a provider that forbids scans (residual_scan=False); "
                "push down at least one condition",
            )

- path: `querysource/qsurl/translate.py`
  lines: 12-17
  symbol: `IDENT_RE / _TEXT_OPS`
  excerpt: |
    IDENT_RE: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    _CMP = ("<", "<=", ">", ">=")
    _TEXT_OPS: frozenset[str] = frozenset({
        "contains", "not_contains", "icontains", "not_icontains",
        "startswith", "istartswith", "endswith", "iendswith",
    })

## Notes

- Pushdown encodings into the legacy conditions dialect: `==` -> `{col: v}`; `!=` -> `{"col!": v}`; list value -> `{col: [..]}` (needs `in_list`); `< <= > >=` -> `{col: {op: v}}`; `is_null` -> `{col: "null"}`, `not_null` -> `{col: "!null"}`; text ops -> `{col: {"contains": v}}` (needs `text_match`, operand >= 3 chars via `validate_partial_match`).
- Consequence for OData: Power Query range folding such as `Date ge X and Date lt Y` puts TWO conditions on one column — the second stays residual today ("duplicate keys stay residual"), which defeats window pushdown. Worth a design note / possible IR->conditions improvement (e.g. `{col: {">=": x, "<": y}}` if the parser accepts multi-operator dicts — not verified here).
- Identifiers are restricted to `^[A-Za-z_][A-Za-z0-9_]*$` (`_check_identifier`, lines 130-133) — an injection guard an OData parser must keep.
- `functions` and `navigation` capabilities raise `QSUrlError("unsupported")` (phase 1), so OData `tolower()/year()`-style functions have no IR target yet beyond the fixed text operators.
