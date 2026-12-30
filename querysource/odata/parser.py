"""Compile OData system query options into the qsurl IR."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from lark import Lark, Token, Transformer, UnexpectedInput, v_args
from lark.exceptions import VisitError

from ..qsurl import capabilities as caps
from .errors import ODataError
from .schema import ROWID, EdmProperty, EntitySchema

_GRAMMAR = (Path(__file__).with_name("grammar.lark")).read_text(encoding="utf-8")
_FILTER = Lark(_GRAMMAR, start="start", parser="lalr")
_ORDERBY = Lark(_GRAMMAR, start="orderby", parser="lalr")
SYSTEM_OPTIONS: frozenset[str] = frozenset(
    {
        "$select",
        "$filter",
        "$orderby",
        "$top",
        "$skip",
        "$skiptoken",
        "$count",
        "$format",
    }
)
UNSUPPORTED_OPTIONS: frozenset[str] = frozenset({"$expand", "$apply", "$search", "$compute", "$levels"})
_CMP: dict[str, str] = {"eq": "==", "ne": "!=", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}
_REVERSED_CMP: dict[str, str] = {"==": "==", "!=": "!=", ">": "<", ">=": "<=", "<": ">", "<=": ">="}
_TEXT_OPS = frozenset({"contains", "icontains", "startswith", "istartswith", "endswith", "iendswith"})
_Literal = tuple[bool | int | float | str | None, str | None]
_Operand = tuple[Token | _Literal, bool]


def _property(schema: EntitySchema, name: str, target: str) -> EdmProperty:
    """Resolve an OData property and guard against filtering or sorting a positional key."""
    if name == ROWID and target != "$select":
        raise ODataError("unsupported", "The positional key cannot be filtered or ordered.", target=target)
    prop = schema.property(name)
    if prop is None:
        raise ODataError("parse", f"Unknown property {name[:80]!r}.", target=target)
    return prop


def _leaf(column: str, expression: str, value: object, dtype: str | None = None) -> dict:
    """Build a qsurl leaf for a comparison or membership test."""
    node = {"column": column, "expression": expression, "value": value}
    if dtype is not None:
        node["dtype"] = dtype
    return node


def _partition_comparison(schema: EntitySchema, prop: EdmProperty, expression: str, literal: _Literal) -> dict:
    """Lower a virtual date comparison to local day bounds on the source column."""
    value, dtype = literal
    if dtype != "date" or not isinstance(value, str) or expression == "!=":
        raise ODataError("unsupported", "Unsupported virtual date comparison.", target="$filter")
    day = date.fromisoformat(value)
    source = schema.property(schema.partition_column or "")
    day_only = source is not None and source.edm_type == "Edm.Date"

    def bound(operator: str, day: date) -> dict:
        """Return a physical date or timestamp comparison at the given local day boundary."""
        if day_only:
            return _leaf(prop.column, operator, day.isoformat(), "date")
        midnight = datetime.combine(day, time.min, tzinfo=ZoneInfo(schema.timezone))
        return _leaf(prop.column, operator, midnight.isoformat(), "datetime")

    if expression == ">=" or expression == "<":
        return bound(expression, day)
    tomorrow = day + timedelta(days=1)
    if expression == ">":
        return bound(">=", tomorrow)
    if expression == "<=":
        return bound("<", tomorrow)
    return {"and": [bound(">=", day), bound("<", tomorrow)]}


class _ToIR(Transformer):
    """Lark tree to IR filter nodes, resolving property names through the schema."""

    def __init__(self, schema: EntitySchema) -> None:
        super().__init__()
        self.schema = schema

    def or_(self, children: list[dict]) -> dict:
        """Collapse same-column equality disjunctions and retain separate null checks."""
        if len(children) == 1:
            return children[0]
        nodes = [node for child in children for node in child.get("or", [child])]
        expressions = {"==", "is_null"}
        if all(node.get("expression") in expressions for node in nodes):
            columns = {node["column"] for node in nodes}
            equalities = [node for node in nodes if node["expression"] == "=="]
            dtypes = {node.get("dtype") for node in equalities}
            if len(columns) == 1 and len(equalities) > 1 and len(dtypes) == 1:
                values = []
                for node in equalities:
                    value = node["value"]
                    values.extend(value if isinstance(value, list) else [value])
                first = equalities[0]
                merged = _leaf(first["column"], "==", values, first.get("dtype"))
                nodes = [node for node in nodes if node["expression"] == "is_null" or node is first]
                nodes[nodes.index(first)] = merged
        return nodes[0] if len(nodes) == 1 else {"or": nodes}

    def and_(self, children: list[dict]) -> dict:
        """Flatten conjunctions so the splitter sees physical range bounds."""
        if len(children) == 1:
            return children[0]
        return {"and": [node for child in children for node in child.get("and", [child])]}

    def not_(self, children: list[dict]) -> dict:
        """Preserve unary negation as an IR subtree."""
        return {"not": children[0]}

    def plain(self, children: list[Token | _Literal]) -> _Operand:
        """Keep ordinary operands case-sensitive."""
        return children[0], False

    @v_args(inline=True)
    def case_call(self, _function: Token, operand: _Operand) -> _Operand:
        """Mark either case conversion for case-insensitive text matching."""
        return operand[0], True

    def literal(self, children: list[Token]) -> _Literal:
        """Convert literal tokens and express datetimes in the slug's zone."""
        token = children[0]
        text = str(token)
        match token.type:
            case "NULL":
                return None, None
            case "TRUE" | "FALSE":
                return token.type == "TRUE", None
            case "INT":
                return int(text), None
            case "DECIMAL":
                value = float(text)
                if not -float("inf") < value < float("inf"):
                    raise ValueError("Decimal outside the supported numeric range.")
                return value, None
            case "STRING":
                return text[1:-1].replace("''", "'"), None
            case "DATE":
                date.fromisoformat(text)
                return text, "date"
            case "DATETIMEOFFSET":
                # A timestamp column without a zone retains only the local wall-clock digits.
                moment = datetime.fromisoformat(text).astimezone(ZoneInfo(self.schema.timezone))
                # Zone offsets change whole seconds only. datetime truncates finer provider precision.
                if fraction := re.search(r"\.\d{7,}", text):
                    rendered = moment.isoformat(timespec="microseconds")
                    return rendered.replace(f".{moment.microsecond:06d}", fraction[0], 1), "datetime"
                return moment.isoformat(), "datetime"
            case _:  # GUID
                return text, None

    @v_args(inline=True)
    def comparison(self, lhs: _Operand, operator: Token, rhs: _Operand) -> dict:
        """Lower a comparison between a property and a literal."""
        left, left_case = lhs
        right, right_case = rhs
        expression = _CMP[str(operator)]
        if isinstance(right, Token) and not isinstance(left, Token):
            left, right = right, left
            expression = _REVERSED_CMP[expression]
        if not isinstance(left, Token):
            raise ODataError("parse", "A comparison needs a property.", target="$filter")
        prop = _property(self.schema, str(left), "$filter")
        if isinstance(right, Token):
            _property(self.schema, str(right), "$filter")
        if left_case or right_case or isinstance(right, Token):
            raise ODataError("unsupported", "Unsupported comparison operands.", target="$filter")
        value, dtype = right
        if value is None:
            if expression not in {"==", "!="}:
                raise ODataError("parse", "Null requires eq or ne.", target="$filter")
            return {"column": prop.column, "expression": "is_null" if expression == "==" else "not_null"}
        if prop.virtual:
            return _partition_comparison(self.schema, prop, expression, right)
        return _leaf(prop.column, expression, value, dtype)

    @v_args(inline=True)
    def in_expr(self, name: Token, *literals: _Literal) -> dict:
        """Lower membership, splitting out null and expanding virtual day comparisons."""
        prop = _property(self.schema, str(name), "$filter")
        values = [item for item in literals if item[0] is not None]
        nodes = []
        if prop.virtual:
            nodes.extend(_partition_comparison(self.schema, prop, "==", item) for item in values)
        elif values:
            dtypes = {item[1] for item in values}
            if len(dtypes) != 1:
                raise ODataError("parse", "Incompatible membership literal types.", target="$filter")
            nodes.append(_leaf(prop.column, "==", [item[0] for item in values], values[0][1]))
        if len(values) < len(literals):
            nodes.append({"column": prop.column, "expression": "is_null"})
        return nodes[0] if len(nodes) == 1 else {"or": nodes}

    @v_args(inline=True)
    def bool_call(self, function: Token, lhs: _Operand, rhs: _Operand) -> dict:
        """Map text functions onto the corresponding case-sensitive or insensitive operator."""
        left, left_case = lhs
        right, right_case = rhs
        prop = _property(self.schema, str(left), "$filter") if isinstance(left, Token) else None
        if isinstance(right, Token):
            _property(self.schema, str(right), "$filter")
        if prop is None or isinstance(right, Token) or not isinstance(right[0], str) or right[1]:
            raise ODataError("unsupported", "A text function needs a property followed by a string.", target="$filter")
        if prop.virtual:
            raise ODataError("unsupported", "Text functions on virtual dates are unsupported.", target="$filter")
        op = f"i{function}" if left_case or right_case else str(function)
        return _leaf(prop.column, op, right[0])

    def unsupported_expr(self, _children: list[object]) -> dict:
        """Reject functions, arithmetic and navigation outside the IR subset."""
        raise ODataError("unsupported", "Unsupported filter expression.", target="$filter")


def parse_filter(schema: EntitySchema, text: str) -> dict | None:
    """Compile one $filter expression to an IR filter node (root and/or), or None when empty.

    Raises:
        ODataError: "parse" for malformed input or unknown properties, "unsupported" for
            functions and operators outside the subset or for filters on __rowid.
    """
    if not text.strip():
        return None
    try:
        node = _ToIR(schema).transform(_FILTER.parse(text))
    except UnexpectedInput:
        raise ODataError("parse", "Malformed filter expression.", target="$filter") from None
    except RecursionError:
        raise ODataError("parse", "Filter expression is nested too deeply.", target="$filter") from None
    except VisitError as error:
        if isinstance(error.orig_exc, ODataError):
            raise error.orig_exc from None
        if isinstance(error.orig_exc, (ValueError, OverflowError)):
            raise ODataError("parse", "Invalid filter literal or date bound.", target="$filter") from None
        raise
    return node if "and" in node or "or" in node else {"and": [node]}


def _sort(schema: EntitySchema, text: str) -> list[dict]:
    """Compile order keys and restrict virtual dates to the final key."""
    try:
        keys = _ORDERBY.parse(text).children
    except UnexpectedInput:
        raise ODataError("parse", "Malformed order expression.", target="$orderby") from None
    result = []
    for index, key in enumerate(keys):
        name, *directions = key.children
        prop = _property(schema, str(name), "$orderby")
        if prop.virtual and index != len(keys) - 1:
            raise ODataError("unsupported", "A virtual date must be the last order key.", target="$orderby")
        result.append({"column": prop.column, "order": str(directions[0]) if directions else "asc"})
    return result


def _window(options: Mapping[str, str], name: str) -> int | None:
    """Parse a nonnegative decimal window value."""
    value = options.get(name)
    if value is None:
        return None
    if value.isascii() and value.isdecimal():
        try:
            return int(value)
        except ValueError:
            pass
    raise ODataError("parse", "Expected a nonnegative integer.", target=name)


def _filter_capabilities(node: dict) -> set[str]:
    """Derive capabilities from the final filter, after equality and virtual-date rewrites."""
    if "and" in node:
        return set().union(*(_filter_capabilities(child) for child in node["and"]))
    if "or" in node:
        return {caps.OR}.union(*(_filter_capabilities(child) for child in node["or"]))
    if "not" in node:
        return {caps.NOT, *_filter_capabilities(node["not"])}
    if node["expression"] in {"is_null", "not_null"}:
        return {caps.NULL_CHECK}
    if isinstance(node.get("value"), list):
        return {caps.IN_LIST}
    if node["expression"] in _TEXT_OPS:
        return {caps.TEXT_MATCH}
    return set()


def parse_query_options(schema: EntitySchema, query: Mapping[str, str]) -> dict:
    """Return the qsurl IR {slug, fields, filter, sort, limit, offset, distinct, requires}.

    limit/offset carry $top/$skip as given; the raw $skiptoken is returned under "skiptoken" and
    the requested property names under "select". requires lists tokens in caps.ALL order.

    Raises:
        ODataError: "parse" or "unsupported".
    """
    options: dict[str, str] = {}
    getall = getattr(query, "getall", None)
    for name in query:
        if not name.startswith("$"):
            continue
        if name in options or (getall is not None and len(getall(name)) > 1):
            raise ODataError("parse", "Duplicate system query option.", target=name[:80])
        if name in UNSUPPORTED_OPTIONS or name not in SYSTEM_OPTIONS:
            raise ODataError("unsupported", "Unsupported system query option.", target=name[:80])
        options[name] = query[name]

    count = options.get("$count", "false")
    if count == "true":
        raise ODataError("unsupported", "Counting is unsupported.", target="$count")
    if count != "false":
        raise ODataError("parse", "Expected true or false.", target="$count")
    if options.get("$format", "json") != "json":
        raise ODataError("unsupported", "Only the json format is supported.", target="$format")

    select = None
    fields: list[str] = []
    if "$select" in options:
        select = [name.strip() for name in options["$select"].split(",")]
        for name in select:
            prop = _property(schema, name, "$select")
            if prop.name != ROWID and prop.column not in fields:
                fields.append(prop.column)
    filter_ = parse_filter(schema, options.get("$filter", ""))
    sort = _sort(schema, options["$orderby"]) if "$orderby" in options else []
    limit = _window(options, "$top")
    offset = _window(options, "$skip")
    needed = {caps.FILTER, *_filter_capabilities(filter_)} if filter_ is not None else set()
    for present, capability in (
        (bool(fields), caps.SELECT),
        (bool(sort), caps.SORT),
        (limit is not None, caps.LIMIT),
        (offset is not None, caps.OFFSET),
    ):
        if present:
            needed.add(capability)
    return {
        "slug": schema.slug,
        "fields": fields,
        "filter": filter_,
        "sort": sort,
        "limit": limit,
        "offset": offset,
        "distinct": False,
        "requires": [capability for capability in caps.ALL if capability in needed],
        "select": select,
        "skiptoken": options.get("$skiptoken"),
    }
