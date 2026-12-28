---
id: F015
query_id: "Q027"
type: read
intent: "qsurl grammar: operator vocabulary to map from OData $filter."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-015]
---

# F015 — qsurl grammar (Lark, LALR): operator vocabulary to map from OData $filter

## Summary

`grammar.lark` (81 lines, LALR with contextual lexer, mirrored by `rust/qsurl/src/parser.rs`). Boolean structure: `or_expr` (`|`) > `and_expr` (`&`) > `unary` (`!`) > `atom` (parenthesised or comparison). CMP tokens: `= == != < <= > >= ~ ~* !~ !~* ^= ^=* $= $=* =~ =~*`. Literals: `null true false DATETIME DATE NUMBER STRING`; lists `(a,b)`; function calls and dotted paths are grammatical but rejected at translation. Pipes: `:sort(+a,-b) :top/:limit(n) :skip/:offset(n) :distinct`. Every OData operator in the brief (`eq ne gt ge lt le and or not contains startswith endswith in`) has a 1:1 IR `expression`.

## Citations

- path: `querysource/qsurl/grammar.lark`
  lines: 26-32
  symbol: `start / selection / filter`
  excerpt: |
    start: prefix? SLUG selection? filter? pipe*
    
    prefix: "/queries/" | "queries/" | "/"
    selection: "{" field ("," field)* ","? "}"
    field: path (":as" "(" IDENT ")")?
    path: IDENT ("." IDENT)*
    filter: "?" expr

- path: `querysource/qsurl/grammar.lark`
  lines: 34-42
  symbol: `expr precedence`
  excerpt: |
    ?expr: or_expr
    ?or_expr: and_expr ("|" and_expr)*
    ?and_expr: unary ("&" unary)*
    ?unary: "!" unary -> not_expr
          | atom
    ?atom: "(" expr ")"
         | comparison
    
    comparison: operand (CMP operand)?

- path: `querysource/qsurl/grammar.lark`
  lines: 44-52
  symbol: `operand / list / call / literal`
  excerpt: |
    ?operand: list
            | literal
            | call
            | path
    
    list: "(" literal ("," literal)* ")"
    call: IDENT "(" [operand ("," operand)*] ")"
    
    literal: NULL | TRUE | FALSE | DATETIME | DATE | NUMBER | STRING

- path: `querysource/qsurl/grammar.lark`
  lines: 54-61
  symbol: `pipes`
  excerpt: |
    pipe: ":" (sort_pipe | top_pipe | skip_pipe | distinct_pipe | unknown_pipe)
    sort_pipe: SORT_KW "(" sort_key ("," sort_key)* ")"
    top_pipe: TOP_KW "(" INT ")"
    skip_pipe: SKIP_KW "(" INT ")"
    distinct_pipe: DISTINCT_KW
    unknown_pipe: IDENT ("(" /[^)]+/ ")")?
    sort_key: SORT_DIR? path
    SORT_DIR: "-" | "+"

- path: `querysource/qsurl/grammar.lark`
  lines: 68-78
  symbol: `terminals (CMP, literals)`
  excerpt: |
    SLUG: /[A-Za-z0-9_-]+/
    IDENT: /[A-Za-z_][A-Za-z0-9_]*/
    CMP: "!~*" | "^=*" | "$=*" | "=~*" | "~*" | "==" | "!=" | "!~" | "<=" | ">=" | "=~" | "^=" | "$=" | "<" | ">" | "=" | "~"
    NULL.2: /null(?![A-Za-z0-9_])/
    TRUE.2: /true(?![A-Za-z0-9_])/
    FALSE.2: /false(?![A-Za-z0-9_])/
    DATETIME.3: /\d\d\d\d-\d\d-\d\dT\d\d:\d\d(:\d\d)?(Z|[+-]\d\d:\d\d)?/
    DATE.2: /\d\d\d\d-\d\d-\d\d/
    NUMBER: /-?\d+(\.\d+)?/
    INT: /\d+/
    # ... (excerpt = lines 68-77)

- path: `querysource/qsurl/grammar.lark`
  lines: 1-2
  symbol: `header`
  excerpt: |
    // qsurl grammar v1 — mirrors rust/qsurl/src/parser.rs (phase 1). Parser: LALR (contextual lexer).
    // Any change here MUST be mirrored in the Rust crate and covered by tests/qsurl/corpus.json.

## Notes

- OData -> IR `expression` map implied: eq->`==`, ne->`!=`, gt/ge/lt/le->`> >= < <=`, `eq null`->`is_null`, `ne null`->`not_null`, `in (..)`->`==` with list value, contains/startswith/endswith->same names (case-sensitive), and/or/not->tree nodes.
- The grammar file states any change MUST be mirrored in the Rust crate and `tests/qsurl/corpus.json`. An OData `$filter` grammar would be a NEW grammar (new lark file or hand parser), not an edit of this one; `lark` is already a dependency (FC-037).
- Slug charset is `[A-Za-z0-9_-]+`; OData entity-set names (SimpleIdentifier) cannot contain `-` — slugs with hyphens need a name mapping in the service document/CSDL [cross-lane: type=external, intent=confirm CSDL SimpleIdentifier rules for EntitySet names vs slug charset].
