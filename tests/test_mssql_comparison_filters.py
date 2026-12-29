"""SQL Server comparison-dict and SELECT/TOP rendering on both parser paths."""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from querysource.models import QueryObject
from querysource.parsers import sqlserver as mssqlmod
from querysource.parsers.sqlserver import msSQLParser

SQL = "SELECT * FROM t {where_cond}"


def _rust_supports() -> bool:
    """Return whether the staged Rust extension includes comparison-dict support."""
    if not mssqlmod.HAS_RUST:
        return False
    try:
        rendered = mssqlmod._rs.mssql_filter_conditions(SQL, {"n": {">": 1}}, {})
    except Exception:  # pylint: disable=W0718
        return False
    return "n > 1" in rendered


RUST_AVAILABLE = _rust_supports()
PATHS = [
    pytest.param(
        "rust",
        marks=pytest.mark.skipif(not RUST_AVAILABLE, reason="stale _qs_parsers: rebuild Rust extension"),
    ),
    "cython",
]

CORPUS = [
    ({"price": {">": 1}}, "price > 1"),
    ({"price": {">=": 1, "<": 5}}, "(price >= 1 AND price < 5)"),
    ({"ratio": {">": 1.5}}, "ratio > 1.5"),
    ({"whole": {">": 1.0}}, "whole > 1.0"),
    ({"enabled": {">": True}}, "enabled > 1"),
    ({"name": {">": "o'brien"}}, "name > 'o''brien'"),
    ({"quoted": {">": "'already'"}}, "quoted > 'already'"),
    ({"text": {">": "true"}}, "text > 'true'"),
    ({"text": {">": "True"}}, "text > 'True'"),
    ({"text": {">": "False"}}, "text > 'False'"),
    ({"created": {">": date(2024, 1, 2)}}, "created > '2024-01-02'"),
    ({"not_finite": {">": float("nan")}}, "not_finite > 'nan'"),
    ({"not_finite": {">": float("inf")}}, "not_finite > 'inf'"),
    ({"price|": {">": 1}}, "price > 1"),
]


def _make_parser(filter_: dict[str, Any], query: str = SQL) -> msSQLParser:
    """Build a parser with the supplied filter state."""
    parser = msSQLParser(definition=None, conditions=QueryObject(query_raw=query), query=query)
    parser.cond_definition = {}
    parser.filter = filter_
    return parser


async def _render(path: str, filter_: dict[str, Any]) -> str:
    """Render a comparison filter through the selected implementation."""
    if path == "rust":
        return mssqlmod._rs.mssql_filter_conditions(SQL, filter_, {})
    return await _make_parser(filter_)._filter_conditions_cy(SQL)


def _where_body(sql: str) -> str | None:
    """Return the exact predicate after the query's WHERE clause."""
    if " WHERE " not in sql:
        return None
    return sql.split(" WHERE ", 1)[1].strip()


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("filter_,expected", CORPUS)
async def test_mssql_comparison_rendering(
    path: str, filter_: dict[str, Any], expected: str
) -> None:
    """Comparison dictionaries render identical safe T-SQL on both paths."""
    assert _where_body(await _render(path, filter_)) == expected


@pytest.mark.parametrize("path", PATHS)
async def test_mssql_unsafe_comparison_key_is_dropped(path: str) -> None:
    """Unsafe identifiers never become SQL conditions."""
    assert _where_body(await _render(path, {"a;b": {">": 1}})) is None


BUILD_CASES = [
    (
        "SELECT * FROM t {filter}",
        {"price": {">": 1}},
        [],
        0,
        "SELECT * FROM t WHERE price > 1",
    ),
    (
        "SELECT * FROM t {filter}",
        {"price": {">=": 1, "<": 5}},
        [],
        0,
        "SELECT * FROM t WHERE (price >= 1 AND price < 5)",
    ),
    (
        "SELECT * FROM t {filter}",
        {},
        [],
        0,
        "SELECT * FROM t",
    ),
    (
        "SELECT {fields} FROM t {filter}",
        {},
        [],
        10,
        "SELECT TOP 10 * FROM t",
    ),
    (
        "SELECT * FROM t {filter}",
        {},
        ["a"],
        10,
        "SELECT TOP 10 a FROM t",
    ),
    (
        "SELECT {fields} FROM t {filter}",
        {},
        None,
        0,
        "SELECT * FROM t",
    ),
    ("SELECT * FROM t {filter} {limit}", {}, ["a"], 10, "SELECT TOP 10 a FROM t"),
    ("SELECT {fields} FROM t {filter} {offset} {limit}", {}, ["a"], 10, "SELECT TOP 10 a FROM t"),
    ("SELECT a FROM t {filter} {limit}", {}, [], 10, "SELECT a FROM t"),
    ("SELECT {limit} {fields} FROM t {filter} {limit}", {}, ["a"], 10, "SELECT TOP 10 a FROM t"),
]


@pytest.mark.parametrize("query,filter_,fields,limit,expected", BUILD_CASES)
async def test_mssql_build_query_context_rows(
    query: str,
    filter_: dict[str, Any],
    fields: list[str] | None,
    limit: int,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Full build_query rendering covers every SQL Server context-table row."""
    monkeypatch.setattr(mssqlmod, "HAS_RUST", False)
    parser = _make_parser(filter_, query)
    parser.fields = fields
    parser.querylimit = limit
    rendered = await parser.build_query()
    assert " ".join(rendered.split()) == expected
