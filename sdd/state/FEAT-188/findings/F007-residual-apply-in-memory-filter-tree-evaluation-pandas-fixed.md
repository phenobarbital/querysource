---
id: F007
query_id: "Q025"
type: read
intent: "Residual (dataframe) application of filters/sort/limit."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-007]
---

# F007 — residual.apply: in-memory filter tree evaluation (pandas), fixed stage order

## Summary

`residual.apply(rows, plan)` applies the `ResidualPlan` in the fixed order filter -> sort -> project -> distinct -> offset -> limit -> rename, on a DataFrame or on a list of records (materialised as a DataFrame and returned as `list[dict]`). `evaluate()` recursively walks the full tree (`and` / `or` / `not` / leaf) — so the residual stage DOES accept the complete boolean tree. Leaf operators supported in memory: `== != < <= > >=` (date/datetime-aware via leaf `dtype`), list membership, `is_null`/`not_null` (empty string counts as null), `contains/not_contains/icontains/not_icontains`, `startswith/endswith/istartswith/iendswith`, `regex/iregex` (RE2 only via pyarrow, length cap 200). Unknown expression -> `QSUrlError("lower")`.

## Citations

- path: `querysource/qsurl/residual.py`
  lines: 21-28
  symbol: `_OPS`
  excerpt: |
    _OPS = {
        "==": operator.eq,
        "!=": operator.ne,
        "<": operator.lt,
        "<=": operator.le,
        ">": operator.gt,
        ">=": operator.ge,
    }

- path: `querysource/qsurl/residual.py`
  lines: 101-144
  symbol: `_leaf_mask`
  excerpt: |
        if expr == "==" and isinstance(value, list):
            return col.isin(value)
        if expr == "!=" and isinstance(value, list):
            return ~col.isin(value)
    
        if expr in _OPS:
            if dtype in ("date", "datetime"):
                left = pd.to_datetime(col, utc=True, errors="coerce")
                right = _utc(value)
                return _OPS[expr](left, right)
    # (excerpt = lines 108-117)

- path: `querysource/qsurl/residual.py`
  lines: 120-129
  symbol: `_leaf_mask (null/contains)`
  excerpt: |
        if expr == "is_null":
            return col.isnull() | (col == "")
        if expr == "not_null":
            return ~(col.isnull() | (col == ""))
    
        if expr in ("contains", "not_contains", "icontains", "not_icontains"):
            mask = col.astype("string").str.contains(
                re.escape(value), case=not expr.endswith("icontains"), na=False, regex=True
            )
            return ~mask if expr.startswith("not_") else mask

- path: `querysource/qsurl/residual.py`
  lines: 147-161
  symbol: `evaluate`
  excerpt: |
        if "and" in node:
            mask = pd.Series(True, index=df.index)
            for child in node["and"]:
                mask = mask & evaluate(df, child)
            return mask
        if "or" in node:
            mask = pd.Series(False, index=df.index)
            for child in node["or"]:
                mask = mask | evaluate(df, child)
            return mask
    # (excerpt = lines 149-158)

- path: `querysource/qsurl/residual.py`
  lines: 164-218
  symbol: `apply`
  excerpt: |
        if plan.is_empty():
            return rows
    
        as_list = not isinstance(rows, pd.DataFrame)
        df = pd.DataFrame([dict(r) for r in rows]) if as_list else rows
    
        if plan.filter is not None:
            mask = evaluate(df, plan.filter)
            df = df[mask]
    
    # (excerpt = lines 181-190)

- path: `querysource/qsurl/residual.py`
  lines: 203-218
  symbol: `apply (distinct/offset/limit/rename)`
  excerpt: |
        if plan.distinct:
            df = df.drop_duplicates()
    
        if plan.offset is not None:
            df = df.iloc[plan.offset:]
    
        if plan.limit is not None:
            df = df.iloc[: plan.limit]
    
        if plan.rename:
    # (excerpt = lines 203-212)

- path: `querysource/qsurl/residual.py`
  lines: 40-41
  symbol: `_MAX_REGEX_PATTERN_LENGTH`
  excerpt: |
    _MAX_REGEX_PATTERN_LENGTH = 200
    _NESTED_QUANTIFIER_RE = re.compile(r"\([^()]*[+*][^()]*\)[+*]")

## Notes

- `is_null` treats `""` as null (line 121) — differs from OData `eq null` semantics; note for the $filter mapping.
- Residual evaluation runs synchronously on the event-loop thread (comment at lines 30-39) and is guarded by `QSURL_MAX_RESIDUAL_ROWS` in `QS._apply_residual` (FC-036).
- The brief mentions `filters.py`, `flt.py`, `transforms.py` for the post-filter residue; in the current codebase the residual stage for the URL front-end is this module, not those files [cross-lane: type=wiki, intent=locate filters.py / flt.py / transforms.py named by the brief and confirm whether they are legacy QS post-processing unrelated to qsurl].
