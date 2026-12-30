"""FEAT-191: qsurl literals are data, even when they look like parser syntax."""
from __future__ import annotations

import pytest

from querysource.qsurl import QSUrlError
from querysource.qsurl import capabilities as caps
from querysource.qsurl.translate import _literal_pushable, split

BASE = frozenset({"select", "filter", "in_list", "null_check"})
PG = BASE | {"alias", "sort", "limit", "offset", caps.TEXT_MATCH, caps.RANGE}
CASSANDRA = BASE | {"limit"}

SYNTAX = [
    "!x",
    "null",
    "None",
    "true",
    "@today",
    "BETWEEN 1 AND 2",
    "not  between 1 and 2",
    "TODAY",
    "CURRENT_DATE",
    "[1]",
    "{x}",
    "'x'",
]


def _ir(**over) -> dict:
    ir = {
        "slug": "s",
        "fields": [],
        "filter": None,
        "sort": [],
        "limit": None,
        "offset": None,
        "distinct": False,
        "requires": [],
    }
    ir.update(over)
    return ir


def _leaf(col, expr, value=None, **extra) -> dict:
    d = {"column": col, "expression": expr, **extra}
    if value is not None:
        d["value"] = value
    return d


def _assert_in_memory(leaf: dict) -> None:
    conditions, plan = split(_ir(filter={"and": [leaf]}), PG)
    assert "filter" not in conditions
    assert plan.filter == {"and": [leaf]}


@pytest.mark.parametrize("expr", ["==", "!=", "<"])
@pytest.mark.parametrize("value", SYNTAX)
def test_syntax_like_scalar_stays_in_memory(expr, value):
    _assert_in_memory(_leaf("a", expr, value))


@pytest.mark.parametrize("expr", ["==", "!="])
@pytest.mark.parametrize(
    "value",
    [["<", "x"], ["is not", "x"], ["2026-01-01", "2026-01-02"], ["a", "null"]],
)
def test_syntax_like_list_stays_in_memory(expr, value):
    _assert_in_memory(_leaf("a", expr, value))


@pytest.mark.parametrize(
    "leaf,key,value",
    [
        (_leaf("a", "==", "O'Brien"), "a", "O'Brien"),
        (_leaf("a", "==", "12345"), "a", "12345"),
        (_leaf("a", "!=", "x"), "a!", "x"),
        (_leaf("a", "==", ["a", "b"]), "a", ["a", "b"]),
        (_leaf("a", "==", 5), "a", 5),
        (_leaf("a", "==", True), "a", True),
        (_leaf("a", "is_null"), "a", "null"),
        (_leaf("a", "contains", "!x!"), "a", {"contains": "!x!"}),
    ],
)
def test_ordinary_literal_is_pushed(leaf, key, value):
    conditions, plan = split(_ir(filter={"and": [leaf]}), PG)
    assert conditions["filter"] == {key: value}
    assert plan.filter is None


def test_only_the_syntax_like_leaf_stays_in_memory():
    pushed = _leaf("a", "==", "x")
    residual = _leaf("b", "==", "null")
    conditions, plan = split(_ir(filter={"and": [pushed, residual]}), CASSANDRA, residual_scan=False)
    assert conditions["filter"] == {"a": "x"}
    assert plan.filter == {"and": [residual]}


def test_syntax_like_only_filter_hits_cost_guard():
    with pytest.raises(QSUrlError) as exc:
        split(_ir(filter={"and": [_leaf("a", "==", "null")]}), CASSANDRA, residual_scan=False)
    assert exc.value.kind == "cost"


@pytest.mark.parametrize("limit", [None, 10])
def test_unfiltered_query_passes_cost_guard(limit):
    conditions, plan = split(_ir(limit=limit), CASSANDRA, residual_scan=False)
    assert "filter" not in conditions
    assert plan.filter is None
    assert conditions.get("_limit") == limit


@pytest.mark.parametrize("expression", ["==", "contains"])
def test_literal_with_a_brace_placeholder_stays_in_memory(expression: str) -> None:
    """Braces are template syntax anywhere in a value, not only at its start."""
    leaf = {"column": "a", "expression": expression, "value": "a {filter} b"}
    assert _literal_pushable(leaf) is False
