---
id: F031
query_id: "Q048"
type: read
intent: "Filter operator doc (existing operator vocabulary)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-031]
---

# F031 — docs/FILTER_OPERATORS.md: the pushdown text-operator vocabulary (20 partial-matching operators) and per-dialect rendering

## Summary

113-line doc of the dict-valued operators accepted by `where_cond` / `filter` in the legacy conditions dialect: `like, ilike, startswith, istartswith, endswith, iendswith, contains, icontains, regex, iregex` and their `not_` forms. `contains`-family operands need at least 3 characters; values are escaped and quoted by the dialect builder (PostgreSQL `LIKE/ILIKE`, generic SQL / SQL Server `LIKE ... ESCAPE '!'` with `LOWER()` for case-insensitive, BigQuery). `regex` forms are PostgreSQL-only (`ParserError` elsewhere). One operator per field: a partial-matching operator cannot be combined with another key on the same field. Invalid use raises `ParserError` (HTTP 400).

## Citations

- path: `docs/FILTER_OPERATORS.md`
  lines: 3-9
  symbol: `syntax`
  excerpt: |
    `where_cond` / `filter` accept a dict value whose single key is a partial-matching operator:
    
    ```json
    {
      "where_cond": {"full_name": {"startswith": "andre"}}
    }
    ```

- path: `docs/FILTER_OPERATORS.md`
  lines: 13-34
  symbol: `Operators table`
  excerpt: |
    | `startswith` | Match a value at the start of a field. | Sensitive | Raw value, escaped, then suffixed with `%`. |
    | `not_startswith` | Do not match a value at the start of a field. | Sensitive | Raw value, escaped, then suffixed with `%`. |
    | `istartswith` | Match a value at the start of a field. | Insensitive | Raw value, escaped, then suffixed with `%`. |
    | `not_istartswith` | Do not match a value at the start of a field. | Insensitive | Raw value, escaped, then suffixed with `%`. |
    | `endswith` | Match a value at the end of a field. | Sensitive | Raw value, escaped, then prefixed with `%`. |
    | `not_endswith` | Do not match a value at the end of a field. | Sensitive | Raw value, escaped, then prefixed with `%`. |
    | `iendswith` | Match a value at the end of a field. | Insensitive | Raw value, escaped, then prefixed with `%`. |
    | `not_iendswith` | Do not match a value at the end of a field. | Insensitive | Raw value, escaped, then prefixed with `%`. |
    | `contains` | Match a value anywhere in a field. | Sensitive | Raw value, at least 3 characters, escaped, then wrapped in `%`. |
    | `not_contains` | Do not match a value anywhere in a field. | Sensitive | Raw value, at least 3 characters, escaped, then wrapped in `%`. |
    # (excerpt = lines 19-28)

- path: `docs/FILTER_OPERATORS.md`
  lines: 48-59
  symbol: `Rendering per dialect`
  excerpt: |
    | `like` | `col LIKE Q(v)` | `col LIKE Q(v)` | `f LIKE Q(v)` |
    | `ilike` | `col ILIKE Q(v)` | `LOWER(col) LIKE LOWER(Q(v))` | `LOWER(f) LIKE LOWER(Q(v))` |
    | `startswith` | `col LIKE Q(E(v)+'%')` | `col LIKE Q(B(v)+'%') ESCAPE '!'` | `f LIKE Q(E(v)+'%')` |
    | `istartswith` | `col ILIKE Q(E(v)+'%')` | `LOWER(col) LIKE LOWER(Q(B(v)+'%')) ESCAPE '!'` | `LOWER(f) LIKE LOWER(Q(E(v)+'%'))` |
    | `endswith` / `iendswith` | as above with `'%'+E(v)` | as above with `'%'+B(v)` | as above |
    | `contains` / `icontains` | as above with `'%'+E(v)+'%'`; operand at least 3 characters | as above | as above |
    | `regex` | `col ~ Q(v)` | `ParserError` | `ParserError` |
    | `iregex` | `col ~* Q(v)` | `ParserError` | `ParserError` |
    | `not_regex` / `not_iregex` | `col !~ Q(v)` / `col !~* Q(v)` | `ParserError` | `ParserError` |
    # (excerpt = lines 50-58)

- path: `docs/FILTER_OPERATORS.md`
  lines: 76-89
  symbol: `Errors`
  excerpt: |
    - `unknown partial-matching operator '<op>' on '<key>'`
    - `<op> on '<key>' requires a string operand`
    - `<op> on '<key>' requires at least 3 characters (got <n>)`
    - `<op> on '<key>': regex operators are not supported by this query parser`
    - `<op> on '<key>': empty regex pattern`
    - `<op> on '<key>': regex pattern too long (<n> > 200 chars)`
    - `<op> on '<key>': regex pattern has a nested quantifier`
    - `one operator per field: '<key>' combines a partial-matching operator with other keys`
    # (excerpt = lines 78-85)

- path: `docs/FILTER_OPERATORS.md`
  lines: 109-113
  symbol: `qsurl cross-reference`
  excerpt: |
    ## qsurl
    
    The [qsurl reference](QSURL.md) uses the same vocabulary: `~`, `~*`, `^=`, `^=*`, `$=`,
    `$=*`, `=~`, and `=~*` map to partial-matching expressions. In particular, the documented
    operator spellings are `~ ~* ^= ^=* $= $=* =~ =~*`.

## Notes

- OData `contains(col,'x')`, `startswith`, `endswith` map onto `contains/startswith/endswith` (case-sensitive). OData has no case-insensitive variants; `tolower(col)` patterns would need the `i*` operators or stay unsupported (`functions` capability is phase-2, FC-005).
- The "at least 3 characters" rule means `contains(col,'ab')` cannot be pushed down and is evaluated in memory (FC-005 `_leaf_pushdown`).
- "one operator per field" is the documented root of the duplicate-key residual rule.
