---
id: F006
query_id: "Q024"
type: read
intent: "Per-driver pushdown capabilities table."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-006]
---

# F006 — Closed capability vocabulary (15 tokens); the per-driver table lives on provider classes

## Summary

`querysource/qsurl/capabilities.py` (47 lines) only declares the closed token vocabulary (`select, alias, filter, or, not, in_list, null_check, text_match, regex, functions, navigation, sort, limit, offset, distinct`), `BASE = {select, filter, in_list, null_check}`, `UNSUPPORTED_PHASE1 = {functions, navigation}` and `validate()`. The per-driver table is NOT here: it is a class attribute `capabilities` (+ `residual_scan`) on each provider (see FC-034). No provider declares `or`, `not`, `regex` or `distinct`, so those are always residual.

## Citations

- path: `querysource/qsurl/capabilities.py`
  lines: 8-22
  symbol: `capability tokens`
  excerpt: |
    SELECT = "select"
    ALIAS = "alias"
    FILTER = "filter"
    OR = "or"
    NOT = "not"
    IN_LIST = "in_list"
    NULL_CHECK = "null_check"
    TEXT_MATCH = "text_match"
    REGEX = "regex"
    FUNCTIONS = "functions"
    # (excerpt = lines 8-17)

- path: `querysource/qsurl/capabilities.py`
  lines: 24-29
  symbol: `ALL / BASE / UNSUPPORTED_PHASE1`
  excerpt: |
    ALL: tuple[str, ...] = (
        SELECT, ALIAS, FILTER, OR, NOT, IN_LIST, NULL_CHECK, TEXT_MATCH, REGEX,
        FUNCTIONS, NAVIGATION, SORT, LIMIT, OFFSET, DISTINCT,
    )
    BASE: frozenset[str] = frozenset({SELECT, FILTER, IN_LIST, NULL_CHECK})
    UNSUPPORTED_PHASE1: frozenset[str] = frozenset({FUNCTIONS, NAVIGATION})

- path: `querysource/qsurl/capabilities.py`
  lines: 32-47
  symbol: `validate`
  excerpt: |
        unknown = caps - set(ALL)
        if unknown:
            raise ValueError(f"unknown qsurl capabilities: {sorted(unknown)}")
        return caps
    # (excerpt = lines 44-47)

- path: `querysource/qsurl/capabilities.py`
  lines: 1-5
  symbol: `module docstring`
  excerpt: |
    """Closed capability vocabulary for qsurl (matches the Rust ``Feature`` enum).
    
    The tuple order of ``ALL`` is the Rust declaration order, which is the order the
    IR's ``requires`` list uses. Never sort it alphabetically.
    """

## Notes

- Token order in `ALL` mirrors the Rust `Feature` enum and is the order of the IR `requires` list; an OData front-end that builds the IR in Python must emit `requires` in this order (or reuse `[cap for cap in capabilities.ALL if cap in needed]`, see FC-035).
- There is no capability for `count` — OData `$count` has no IR/capability representation today.
