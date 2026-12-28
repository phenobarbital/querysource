---
id: F092
query_id: "Q084"
type: web_research
intent: "Python building blocks usable under aiohttp without an ASGI stack: libraries for parsing $filter/$orderby/$select into an AST, for generating CSDL, their maturity/licences; hand-written grammar (Lark) as alternative."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FX-011]
---

# F092 — Python libraries for OData query parsing and CSDL generation (framework-free)

## Summary

OBSERVED (PyPI/GitHub metadata and project docs, checked 2026-12-27): there is no maintained, framework-neutral Python OData v4 *server* library; the realistic choice is a parser library plus hand-written service document/CSDL/JSON serializers. `odata-query` (Gorilla, MIT, v1.0.1 released 2026-11-22, "Production/Stable", Python >=3.11, 86 GitHub stars, last push 2026-11-22) is the only actively maintained parser: it turns `$filter` and (since 1.0.0) `$orderby` into an AST (`odata_query.grammar.ODataLexer`/`ODataParser`, `parse_orderby`, nodes in `odata_query.ast`) that can be walked with `NodeVisitor`/`NodeTransformer`, so a custom visitor can emit QuerySource's IR instead of SQL; its core has no web-framework dependency (Django/SQLAlchemy are optional extras, the SQLAlchemy extra is pinned `<2`). Caveats documented by the project itself: "`$count`, `$select`, and `$expand` are not yet supported", `$top`/`$skip` are plain keyword arguments, and single-item lists need a trailing comma (`(item,)`), which deviates from the OData grammar and matters for `in ('a')`; release 0.10.1 fixed an SQL injection in `contains`/`startswith`/`endswith` of its raw-SQL backends. Its hard dependency `sly>=0.4,<0.5` is on a parser generator whose author retired the project ("No further maintenance is expected"; repository archived 2025-12-21). Alternatives: `odata-v4-query` (MIT, v0.4.1 of 2025-11-16, 4 stars, SQLAlchemy/Beanie/PyMongo oriented), `odata-server` (Apache-2.0, alpha 1.0.0a27 of 2025-04-09, hard-wired to Flask + pymongo, uses the `abnf` package), `pyslet` (BSD, alpha, last release 2017, repo idle since 2020); `pyodata` (SAP) and `python-odata` are clients only. For CSDL no maintained generator was found (`pyodataedmmodel`, surfaced by a search, returns 404 on PyPI) — the `$metadata` document is plain XML and is realistically generated with the standard library or lxml. `lark` (MIT, v1.3.1 of 2025-10-27, "Production/Stable", ~6k stars, actively pushed, pure Python, no mandatory dependencies) is a sound base for a hand-written grammar of the subset Power Query emits. Assessment: start from a small Lark (or hand-rolled recursive-descent) grammar for `$filter`/`$orderby`/`$select`, or vendor `odata-query` only as a parser behind an adapter; the hand-written route is the more realistic long-term one because the needed grammar is small, the target is the project's own IR, and `odata-query` carries an archived dependency and grammar deviations.

## Citations

- url: https://pypi.org/project/odata-query/
  title: "odata-query on PyPI (metadata via the PyPI JSON API)"
  kind: primary
  excerpt: |
    version 1.0.1; license MIT; requires_python >=3.11; Development Status :: 5 - Production/Stable
    summary: Parse OData v4 query options ($filter, $orderby, $top, $skip) and transpile them to Django, SQLAlchemy or raw SQL queries.
    requires_dist: python-dateutil>=2.8.1, sly<0.5,>=0.4, django>=5.2; extra == "django", sqlalchemy<2,>=1.4; extra == "sqlalchemy"
    releases: 0.4.0 (2021-06-11) ... 0.11.0 (2026-11-01), 1.0.0 and 1.0.1 (2026-11-22)

- url: https://github.com/gorilla-co/odata-query
  title: "gorilla-co/odata-query (GitHub)"
  kind: primary
  excerpt: |
    Parses to an AST that you can inspect, rewrite and turn into your own target with visitors.
    Licensed under the MIT License. Copyright © Gorillini NV.
    (GitHub API) 86 stars, pushed 2026-11-22, not archived, 23 open issues

- url: https://odata-query.readthedocs.io/en/latest/deviations-and-extensions.html
  title: "odata-query docs — Deviations and Extensions to the OData Spec"
  kind: primary
  excerpt: |
    Close paraphrase: single-item lists need a trailing comma — write (item,) instead of (item), because the grammar cannot tell a one-item list from a parenthesized expression.
    orderby, top and skip are passed as keyword arguments; top and skip must be non-negative integers and skip is applied before top. Options such as $count, $select, and $expand are not yet supported.
    You cannot order by a collection or an entity (InvalidOrderByException).

- url: https://odata-query.readthedocs.io/en/latest/parsing-odata.html
  title: "odata-query docs — Parsing OData"
  kind: primary
  excerpt: |
    Close paraphrase: ODataLexer().tokenize(query) splits a query string into typed tokens and ODataParser().parse(tokens) builds an AST of odata_query.ast nodes (both classes live in odata_query.grammar); the lexer and parser are built with SLY.

- url: https://odata-query.readthedocs.io/en/latest/working-with-ast.html
  title: "odata-query docs — Working with the AST"
  kind: primary
  excerpt: |
    class ComparisonCounter(NodeVisitor):
    def visit_Comparison(self, node: ast.Comparison) -> int:
    count_lhs = self.visit(node.left) or 0
    ...
    count = ComparisonCounter().visit(my_ast)

- url: https://odata-query.readthedocs.io/en/latest/changelog.html
  title: "odata-query changelog"
  kind: primary
  excerpt: |
    1.0.0 (2026-11-22) Added: Support for the $orderby, $top and $skip query options, as the keyword arguments orderby, top and skip ... odata_query.grammar.parse_orderby and the OrderBy and OrderByItem AST nodes ... Parsing a $filter expression is unchanged.
    0.11.0 (2026-11-01): removed Python 3.7 to 3.10 and Django versions before 5.2.
    0.10.1 (2026-11-01): security fix for an SQL injection in the contains, startswith, and endswith functions of the SQL, SQLite, and Athena backends.

- url: https://github.com/dabeaz/sly
  title: "dabeaz/sly (GitHub) — dependency of odata-query"
  kind: primary
  excerpt: |
    I've decided to retire the SLY project. No further maintenance is expected.
    (GitHub API) archived: true; last push 2025-12-21. (PyPI) latest sly release 0.5 on 2022-10-25; odata-query pins sly<0.5,>=0.4 (0.4 released 2020-03-12).

- url: https://pypi.org/project/odata-v4-query/
  title: "odata-v4-query on PyPI"
  kind: primary
  excerpt: |
    version 0.4.1 (2025-11-16); License :: OSI Approved :: MIT License; requires_python >=3.10
    summary: A lightweight, simple and fast parser for OData V4 query options supporting standard query parameters. Provides helper functions to apply OData V4 query options to ORM/ODM queries such as SQLAlchemy, PyMongo and Beanie.
    (GitHub API, daireto/odata-v4-query) 4 stars, pushed 2025-11-16

- url: https://pypi.org/project/odata-server/
  title: "odata-server on PyPI"
  kind: primary
  excerpt: |
    version 1.0.0a27 (2025-04-09); Development Status :: 3 - Alpha; Framework :: Flask; License :: OSI Approved :: Apache Software License
    summary: Python library to create oData v4 APIs
    requires_dist: abnf<2, arrow, pymongo, flask

- url: https://pypi.org/project/pyslet/
  title: "pyslet on PyPI"
  kind: primary
  excerpt: |
    version 0.7.20170805 (2017-08-05); Development Status :: 3 - Alpha; License :: OSI Approved :: BSD License
    (GitHub API, swl10/pyslet) last push 2020-03-31

- url: https://pypi.org/project/pyodata/
  title: "pyodata on PyPI (SAP)"
  kind: primary
  excerpt: |
    version 1.12.3 (2026-12-22); summary: Enterprise ready Python OData client; Apache License Version 2.0; requires lxml>=4.6.5

- url: https://pypi.org/project/lark/
  title: "lark on PyPI"
  kind: primary
  excerpt: |
    version 1.3.1 (2025-10-27); license MIT; Development Status :: 5 - Production/Stable; requires_python >=3.8; summary: a modern parsing library
    (GitHub API, lark-parser/lark) 6065 stars, pushed 2026-12-17; all requires_dist entries are optional extras

- url: https://pypi.org/project/abnf/
  title: "abnf on PyPI"
  kind: primary
  excerpt: |
    version 2.9.1 (2026-10-21); License :: OSI Approved :: MIT License; summary: Parsers for ABNF grammars.; requires_python >=3.10

- url: https://docs.oasis-open.org/odata/odata/v4.01/odata-v4.01-part1-protocol.html
  title: "OData Version 4.01. Part 1: Protocol — conformance (what the parser must do)"
  kind: primary
  excerpt: |
    7. MUST successfully parse the request according to [OData-ABNF] for any supported system query options and either follow the specification or return 501 Not Implemented for any unsupported functionality (section 9.3.1)

## Notes

- Fit with repository conventions (.claude/rules/codebase-conventions.md): none of the candidates pulls in starlette/fastapi/uvicorn or requests when used as a parser only; `odata-server` would pull Flask + pymongo and is therefore out; `odata-query` core adds `sly` and `python-dateutil` only. The conventions also require that user input never be concatenated into SQL — use `odata-query`'s (or our own) AST only, never its raw-SQL visitors.
- Grammar scope actually needed (from FX-003): `$select` = comma list of identifiers; `$orderby` = identifier [asc|desc] list; `$top`/`$skip` = non-negative ints; `$count` = true|false; `$filter` = or / and / not, parentheses, six comparison operators, `in` lists, null/true/false, string ('' escaping), integer/decimal, date, datetimeoffset and guid literals, and the functions contains/startswith/endswith/tolower/toupper plus optionally year/month/day/date. That is ~60 lines of Lark EBNF with an LALR parser; 4.01 requires case-insensitive operator/function names.
- The official OData ABNF (odata-abnf-construction-rules, referenced by the spec as [OData-ABNF]) could in principle be loaded with the `abnf` package, but it is a character-level grammar for the whole URL (hundreds of rules) and yields a parse tree, not a filter AST; not evaluated here — UNVERIFIED as a practical route.
- If `odata-query` is chosen anyway: pre-normalise single-item `in` lists, treat `$select`/`$count` ourselves, pin the version, and watch the SLY dependency (archived upstream; the pin `<0.5` means the 2020 release). Verify its handling of datetimeoffset/date/guid literals and of 4.01 case-insensitive names against the URLs captured from Power BI in the spike.
- Not found / not verified: any maintained Python generator for CSDL XML or validator against the OASIS `edmx`/`edm` XSDs. A CSDL unit test can validate the generated `$metadata` against the official XSD files with lxml (lxml is already a common dependency) — availability of those XSDs under docs.oasis-open.org was not checked in this lane.
- Rust alternative (repo already ships a PyO3 extension in `rust/`): not researched in this lane.
