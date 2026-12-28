---
id: F035
query_id: "Q023-F1"
type: read
intent: "Follow-up: exact IR dict shape as produced by the pure-Python lowering (_fallback._lower / _leaf / _lower_expr)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FC-035]
---

# F035 — Exact IR shape: _fallback._lower() returns {slug, fields, filter, sort, limit, offset, distinct, requires}; filter nodes are and/or/not + leaves

## Summary

`querysource/qsurl/_fallback.py` (418 lines; L234-413 read) is the pure-Python reference of the IR (byte-identical to the Rust output per the parity corpus). `_lower()` returns the dict: `slug`; `fields` (list of `"col"` strings or `{"column","alias"}`); `filter` (`None`, or a node — a single leaf is wrapped as `{"and":[leaf]}`, so the root is always `and`/`or`); `sort` (`[{"column","order":"asc"|"desc"}]`); `limit`; `offset`; `distinct`; `requires` (capability tokens in `capabilities.ALL` order). `_lower_expr` emits `{"and":[...]}`, `{"or":[...]}`, `{"not": node}` and leaves `{"column","expression","value"?,"dtype"?}`; `_leaf` normalises `== null` -> `is_null`, `!= null` -> `not_null`, list values only with `==`/`!=`, text ops add `text_match`, regex adds `regex`, and tags `dtype: date|datetime` for unquoted date literals.

## Citations

- path: `querysource/qsurl/_fallback.py`
  lines: 256-296
  symbol: `_leaf`
  excerpt: |
        m: dict = {"column": _lower_operand(column, requires)}
    
        if op == "==" and value == ("literal", None, None):
            requires.add(capabilities.NULL_CHECK)
            m["expression"] = "is_null"
        elif op == "!=" and value == ("literal", None, None):
            requires.add(capabilities.NULL_CHECK)
            m["expression"] = "not_null"
        elif op in ("==", "!=") and value[0] == "list":
            m["expression"] = op
    # (excerpt = lines 258-267)

- path: `querysource/qsurl/_fallback.py`
  lines: 277-296
  symbol: `_leaf (text ops / dtype)`
  excerpt: |
            requires.add(capabilities.TEXT_MATCH)
            m["expression"] = op
            m["value"] = _lower_operand(value, requires)
        else:
            m["expression"] = op
            m["value"] = _lower_operand(value, requires)
    
        if value[0] == "literal" and value[2] in ("date", "datetime"):
            m["dtype"] = value[2]
        return m
    # (excerpt = lines 287-296)

- path: `querysource/qsurl/_fallback.py`
  lines: 299-329
  symbol: `_lower_expr`
  excerpt: |
        if tag == "not":
            inner = expr[1]
            if inner[0] == "truthy" and _is_column(inner[1]):
                requires.add(capabilities.NULL_CHECK)
                return {"column": _lower_operand(inner[1], requires), "expression": "is_null"}
            requires.add(capabilities.NOT)
            return {"not": _lower_expr(inner, requires)}
        if tag == "and":
            return {"and": [_lower_expr(i, requires) for i in expr[1]]}
        if tag == "or":
    # (excerpt = lines 317-326)

- path: `querysource/qsurl/_fallback.py`
  lines: 332-383
  symbol: `_lower`
  excerpt: |
        return {
            "slug": query["slug"],
            "fields": fields,
            "filter": filter_json,
            "sort": sort,
            "limit": query["limit"],
            "offset": query["offset"],
            "distinct": query["distinct"],
            "requires": requires,
        }
    # (excerpt = lines 374-383)

- path: `querysource/qsurl/_fallback.py`
  lines: 349-355
  symbol: `_lower (filter root normalisation)`
  excerpt: |
        filter_expr = query["filter"]
        if filter_expr is not None:
            needed.add(capabilities.FILTER)
            v = _lower_expr(filter_expr, needed)
            filter_json = v if ("and" in v or "or" in v) else {"and": [v]}
        else:
            filter_json = None

- path: `querysource/qsurl/_fallback.py`
  lines: 238-253
  symbol: `_lower_operand`
  excerpt: |
        if tag == "path":
            segments = operand[1]
            if len(segments) > 1:
                requires.add(capabilities.NAVIGATION)
            return ".".join(segments)
        if tag == "literal":
            return operand[1]
        if tag == "list":
            requires.add(capabilities.IN_LIST)
            return list(operand[1])
    # (excerpt = lines 240-249)

- path: `querysource/qsurl/__init__.py`
  lines: n/a (wiki page content)
  symbol: `parse`
  excerpt: |
    def parse(src: str) -> dict:
        if _rs is not None:
            try:
                return json.loads(_rs.parse(src))
            except ValueError as err:
                raise QSUrlError.from_json(str(err.args[0])) from err
        return _load_fallback().parse(src)

## Notes

- An OData compiler can skip qsurl text entirely and build this dict directly, then call `translate.split(ir, caps, residual_scan=scan)`. It must populate `requires` (`split` only checks it for `functions`/`navigation`) and keep column names matching `IDENT_RE`.
- `not` over a bare column is lowered to `is_null` rather than a `not` node (L317-321) — OData `not (col eq null)` should be lowered analogously to `not_null` to stay pushable.
- The Rust back-end (`rust/qsurl`, `_qsurl*.so`) is preferred when importable; the Lark fallback is lazy. An OData parser could be pure Python (lark is a hard dependency) without touching the Rust crate.
