# TASK-985: OData query-option parser to qsurl IR

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-980, TASK-981, TASK-984
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2. Compiles `$select`, `$filter`, `$orderby`, `$top`, `$skip`, `$skiptoken`, `$count`, `$format` into the qsurl IR dict that `translate.split` already consumes. Before starting, read "Decision for Module 2" in `sdd/state/FEAT-188/spike-results.md` (AC16): if it says to filter the physical timestamp, keep the `_date` rewrite code path but mark the virtual property filter as the fallback documented there.

---

## Scope

- Write the Lark grammar `querysource/odata/grammar.lark` for the `$filter` and `$orderby` subset of spec §3 Module 2.
- Implement `parse_filter` and `parse_query_options` returning the IR `{slug, fields, filter, sort, limit, offset, distinct, requires}`.
- Implement every rule of Module 2: operators, null checks, `in`, text functions with `tolower/toupper`, or-chain → list, literals with `dtype`, virtual `_date` rewrite with per-midnight zone handling, virtual-date ordering (only as the last `$orderby` key, translated to the real column; followed by another key → `unsupported`), `__rowid` rejection, duplicate and malformed options.
- Corpus `tests/odata/corpus.json` and `tests/odata/test_parser.py` (the eight Module 2 tests of spec §4 plus the parser half of `test_odata_virtual_projection`).

**NOT in scope**: paging arithmetic and `$skiptoken` decoding (TASK-987: the parser only returns the raw token under `ir["skiptoken"]`), completing the sort with the key (TASK-987/TASK-991), executing anything.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/grammar.lark` | CREATE | Lark grammar for $filter and $orderby |
| `querysource/odata/parser.py` | CREATE | Compiler to the IR |
| `tests/odata/corpus.json` | CREATE | Filter text to expected IR or error kind |
| `tests/odata/test_parser.py` | CREATE | Corpus-driven and targeted tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from lark import Lark, Transformer, UnexpectedInput              # dependency: pyproject.toml "lark>=1.3.1" (line 119)
from querysource.qsurl import capabilities as caps                # verified: querysource/qsurl/translate.py:8
from querysource.odata.errors import ODataError                   # created by TASK-981
from querysource.odata.schema import EdmProperty, EntitySchema   # created by TASK-984 (spec §2 Data Models)
```

### Existing Signatures to Use
```python
# querysource/qsurl/capabilities.py
SELECT, ALIAS, FILTER, OR, NOT, IN_LIST, NULL_CHECK, TEXT_MATCH, REGEX, FUNCTIONS, NAVIGATION, SORT, LIMIT, OFFSET, DISTINCT  # lines 8-22
ALL: tuple[str, ...]            # line 24 — "requires" lists tokens in this order

# IR consumed by querysource/qsurl/translate.py::split (line 136)
#   filter: None | {"and": [...]} | {"or": [...]} ; nodes: {"and"|"or": [...]}, {"not": node},
#   leaf: {"column": str, "expression": str, "value"?: Any, "dtype"?: "date"|"datetime"}
#   leaf expressions understood by _leaf_pushdown (translate.py:20-73): "==", "!=", "<", "<=", ">", ">=",
#     "is_null", "not_null", "contains", "icontains", "startswith", "istartswith", "endswith", "iendswith"
#   sort: [{"column": str, "order": "asc"|"desc"}]   # verified: translate.py reads s["column"], s.get("order")
#     read translate.py:136-303 for how "fields" items are shaped and match them exactly
# Existing grammar to mirror for packaging and loading: querysource/qsurl/*.lark, loaded in querysource/qsurl/__init__.py

# querysource/odata/schema.py (created by TASK-984; fields fixed by spec §2 Data Models)
class EdmProperty(BaseModel, frozen=True):
    name: str; column: str; edm_type: str; nullable: bool = True
    precision: int | None = None; scale: int | None = None; virtual: bool = False
class EntitySchema(BaseModel, frozen=True):
    entity_set: str; slug: str; properties: tuple[EdmProperty, ...]; key: tuple[str, ...]
    stable_order: tuple[str, ...]; partition_column: str | None; timezone: str = "UTC"
    revision: str; source: Literal["declared", "prepare"]
```

### Does NOT Exist
- ~~an OData parser dependency (`odata-query`)~~ — not in `pyproject.toml`; do not add it
- ~~IR dataclasses~~ — the IR is a plain dict
- ~~`caps.RANGE` in `requires`~~ — provider-only token (TASK-989); never put it in the IR
- ~~arithmetic, lambda (`any`/`all`), `$expand`, `$apply`, `$search` support~~ — all raise `ODataError("unsupported")`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/grammar.lark",
      "action": "CREATE"
    },
    {
      "path": "querysource/odata/parser.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/corpus.json",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/test_parser.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/qsurl/translate.py#split"
  ]
}
```

---

## Implementation Notes

- Load the grammar once at import with `Lark(..., parser="lalr")` from the file next to the module.
- Every Lark exception becomes `ODataError("parse", ...)` with the option name as `target`; never echo more than 80 characters of the input.
- Property names resolve through `schema.property(name)` to `.column`; virtual names never reach the IR as columns.
- Keywords and function names are case-sensitive lower-case, as Power Query emits them.
- `le D` on the virtual date becomes `< D+1` at midnight of the declared zone; compute each midnight independently (DST).

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Read the spike-3 decision — *why*: it decides whether the virtual date is the primary incremental path.
2. Read `translate.py:136-303` and fix the sort and fields item shapes in the contract — *why*: `split` must accept the output unchanged.
3. Write the grammar, then the transformer, then `parse_query_options`.
4. Build the corpus from the Module 2 rules, one entry per rule and per error.

### `querysource/odata/grammar.lark` (CREATE)
```text
// OData v4 $filter / $orderby subset (FEAT-188, spec §3 Module 2).
?start: or_expr
?or_expr: and_expr ("or" and_expr)*            -> or_
?and_expr: not_expr ("and" not_expr)*          -> and_
?not_expr: "not" not_expr                      -> not_
         | primary
?primary: "(" or_expr ")"
        | comparison
        | in_expr
        | bool_call
comparison: operand CMP_OP operand
in_expr: NAME "in" "(" literal ("," literal)* ")"
bool_call: TEXT_FN "(" operand "," operand ")"
?operand: literal | NAME | case_call
case_call: CASE_FN "(" NAME ")"
// FILL IN: literal rule (null, true/false, DATETIMEOFFSET, DATE, GUID, DECIMAL, INT, STRING with '' escape),
// the terminals CMP_OP, TEXT_FN, CASE_FN, NAME, and whitespace handling. Terminal priorities must make
// DATETIMEOFFSET win over DATE and DATE over INT — bounded by test_date_literals_dtype.
// orderby: a second start rule "orderby: NAME (ASC|DESC)? ("," NAME (ASC|DESC)?)*"
```
**Why**: Precedence not > and > or is the OData rule. The inlined (`?`) rules keep the tree small for the transformer.

### `querysource/odata/parser.py` (CREATE)
```python
"""Compile OData system query options into the qsurl IR."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from lark import Lark, Transformer, UnexpectedInput

from ..qsurl import capabilities as caps
from .errors import ODataError
from .schema import ROWID, EntitySchema

_GRAMMAR = (Path(__file__).with_name("grammar.lark")).read_text(encoding="utf-8")
_FILTER = Lark(_GRAMMAR, start="start", parser="lalr")
_ORDERBY = Lark(_GRAMMAR, start="orderby", parser="lalr")
SYSTEM_OPTIONS: frozenset[str] = frozenset({
    "$select", "$filter", "$orderby", "$top", "$skip", "$skiptoken", "$count", "$format",
})
UNSUPPORTED_OPTIONS: frozenset[str] = frozenset({"$expand", "$apply", "$search", "$compute", "$levels"})
_CMP: dict[str, str] = {"eq": "==", "ne": "!=", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}


class _ToIR(Transformer):
    """Lark tree to IR filter nodes, resolving property names through the schema."""

    def __init__(self, schema: EntitySchema) -> None:
        super().__init__()
        self.schema = schema

    # FILL IN: one method per grammar rule (or_, and_, not_, comparison, in_expr, bool_call, case_call,
    # literal alternatives) — bounded by the Module 2 rules; the or-chain-of-eq collapse and the
    # virtual _date rewrite are applied here.


def parse_filter(schema: EntitySchema, text: str) -> dict | None:
    """Compile one $filter expression to an IR filter node (root and/or), or None when empty.

    Raises:
        ODataError: "parse" for malformed input or unknown properties, "unsupported" for
            functions and operators outside the subset or for filters on __rowid.
    """
    # FILL IN: parse, transform, wrap a single leaf or a top-level not in {"and": [...]}.
    raise NotImplementedError


def parse_query_options(schema: EntitySchema, query: Mapping[str, str]) -> dict:
    """Return the qsurl IR {slug, fields, filter, sort, limit, offset, distinct, requires}.

    limit/offset carry $top/$skip as given; the raw $skiptoken is returned under "skiptoken" and
    the requested property names under "select". requires lists tokens in caps.ALL order.

    Raises:
        ODataError: "parse" or "unsupported".
    """
    # FILL IN: reject duplicates (query.getall when available), unsupported options, $count=true,
    # non-integer or negative $top/$skip, $format other than json; ignore options without "$";
    # project the real partition column when its virtual date is selected.
    raise NotImplementedError
```
**Why**: Signatures come from the spec skeleton. `ROWID` is imported from the schema module so the two tasks agree on the reserved name. Returning `select` and `skiptoken` beside the IR keys keeps the handler free of option parsing.

### FILL IN checklist
- [ ] `grammar.lark` — literals, terminals, the `orderby` rule
- [ ] `parser.py::_ToIR` — rule methods, or-chain collapse, `_date` rewrite with zone
- [ ] `parser.py::parse_filter` and `parse_query_options`
- [ ] sort and fields item shapes — verify at `translate.py:136-303`
- [ ] virtual-date ordering rule and its test
- [ ] `corpus.json` and the tests

---

## Acceptance Criteria

- [ ] Each operator, null check, `in`, text function and literal of Module 2 produces the IR written in the corpus.
- [ ] `a eq 1 or a eq 2` → one `==` leaf with `[1, 2]`; a null member keeps a separate `is_null` leaf.
- [ ] `contains(tolower(x),'a')` → `icontains`.
- [ ] `x_date ge D1 and x_date lt D2` → a half-open range on `x` with `dtype` set; a DST day yields correct midnights.
- [ ] `$expand`, `$apply`, `$count=true`, an unknown function, arithmetic → `unsupported`; unknown property, duplicate option, negative `$top` → `parse`.
- [ ] A filter or order on `__rowid` → `unsupported`.
- [ ] `$orderby=x_date desc` and `id,x_date` order by `x` with the same direction; `x_date,id` → `unsupported`; no virtual name reaches `sort`.
- [ ] The output passes `translate.split` without modification for pushable shapes.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_parser.py -q`

---

## Test Specification

```python
# tests/odata/test_parser.py
import json
from pathlib import Path
import pytest
from querysource.odata.errors import ODataError
from querysource.odata.parser import parse_filter, parse_query_options
from querysource.odata.schema import EdmProperty, EntitySchema

CORPUS = json.loads((Path(__file__).with_name("corpus.json")).read_text())

@pytest.fixture
def schema() -> EntitySchema:
    props = (EdmProperty(name="sale_id", column="sale_id", edm_type="Edm.Int64", nullable=False),
             EdmProperty(name="note", column="note", edm_type="Edm.String"),
             EdmProperty(name="created_at", column="created_at", edm_type="Edm.DateTimeOffset"),
             EdmProperty(name="created_at_date", column="created_at", edm_type="Edm.Date", virtual=True))
    return EntitySchema(entity_set="Sales", slug="sales", properties=props, key=("sale_id",),
                        partition_column="created_at", revision="r1", source="declared")

@pytest.mark.parametrize("case", CORPUS, ids=lambda c: c["filter"][:40])
def test_filter_corpus(schema, case):
    if "error" in case:
        with pytest.raises(ODataError) as err:
            parse_filter(schema, case["filter"])
        assert err.value.kind == case["error"]
    else:
        assert parse_filter(schema, case["filter"]) == case["ir"]

# also: test_or_chain_to_in, test_tolower_text_ops, test_date_literals_dtype, test_partition_date_rewrite,
# test_unsupported_options, test_unknown_property, test_odata_virtual_projection (parser half), test_split_accepts_ir
```

---

## Agent Instructions

1. Work in the FEAT-188 feature worktree
   (`parrot sdd worktree ensure --slug querysource-powerbi --feature-id FEAT-188`), never on `dev`.
2. Read the spec section named in Context. Check every `Depends-on` task is `done` in
   `sdd/tasks/index/querysource-powerbi.json`.
3. Re-verify the Codebase Contract before writing code; if something moved, fix the contract first.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands.
5. Stage only the files this task lists. Close with
   `parrot sdd task close TASK-985 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-985
- Feature: querysource-powerbi
- Implementation SHA: 7dfb281642d6f03c08da5824da419a3d18c24b9f
- Closed at (UTC): 2026-12-29T17:37:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | 340 passed, only the 2 failures and 8 errors of issue:3b86ce370b7e |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 759s · Tokens: n/a |
