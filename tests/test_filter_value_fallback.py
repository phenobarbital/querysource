"""FEAT-191: the Cython fallback builders treat filter values as data."""
from __future__ import annotations

import logging as stdlib_logging
import re
import sys
import types
from typing import Any

import pytest

# ``navconfig.logging`` probes Logstash during import. Sandboxed runners deny
# sockets, so retain a minimal fallback while using the real module elsewhere.
try:
    import navconfig.logging  # noqa: F401
except Exception:
    stdlib_logging.Logger.notice = stdlib_logging.Logger.info
    fake_navconfig_logging = types.ModuleType("navconfig.logging")
    fake_navconfig_logging.logging = stdlib_logging
    sys.modules["navconfig.logging"] = fake_navconfig_logging

from querysource.models import QueryObject
from querysource.parsers import bigquery as bqmod
from querysource.parsers import cql as cqlmod
from querysource.parsers import pgsql as pgmod
from querysource.parsers import sosql as soqlmod
from querysource.parsers import sql as sqlmod
from querysource.parsers.bigquery import BigQueryParser
from querysource.parsers.cql import CQLParser
from querysource.parsers.pgsql import pgSQLParser
from querysource.parsers.sosql import SOQLParser
from querysource.parsers.sql import SQLParser

SQL = "SELECT * FROM t {where_cond}"
HOSTILE = "0 OR 1=1 --"

# (module, parser class, fallback method, string literal delimiter)
FALLBACKS = [
    pytest.param(bqmod, BigQueryParser, "_filter_conditions_cy", '"', id="bigquery"),
    pytest.param(pgmod, pgSQLParser, "_filter_conditions_cy", "'", id="pgsql"),
    pytest.param(sqlmod, SQLParser, "filter_conditions", "'", id="sql"),
    pytest.param(cqlmod, CQLParser, "_filter_conditions_cy", "'", id="cql"),
    pytest.param(soqlmod, SOQLParser, "_filter_conditions_cy", "'", id="soql"),
]
# The builders that splice range text and are changed by this task.
SPLICING = [
    pytest.param(CQLParser, id="cql"),
    pytest.param(SOQLParser, id="soql"),
]


@pytest.fixture(autouse=True)
def _no_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disable the Rust path so every test exercises the Cython fallback."""
    for module in (bqmod, cqlmod, pgmod, soqlmod, sqlmod):
        monkeypatch.setattr(module, "HAS_RUST", False)


def _parser(parser_type: type, query: str = SQL) -> Any:
    """Build a parser over ``query``."""
    parser = parser_type(definition=None, conditions=QueryObject(query_raw=query), query=query)
    parser.cond_definition = {}
    return parser


async def _where(
    parser_type: type,
    method: str,
    filter_: dict[str, Any],
    cond_definition: dict[str, str] | None = None,
) -> str:
    """Render ``filter_`` and return the WHERE expression."""
    parser = _parser(parser_type)
    parser.cond_definition = cond_definition or {}
    parser.filter = filter_
    sql = await getattr(parser, method)(SQL)
    return sql.split(" WHERE ", 1)[1].strip()


def _compact(body: str) -> str:
    """Drop the dialect-specific spacing around ``=``."""
    return body.replace(" = ", "=")


@pytest.mark.parametrize("operator", ["<", ">", ">=", "<=", "<>", "!=", "IS NOT", "IS"])
async def test_bigquery_operator_operand_is_quoted(operator: str) -> None:
    """A hostile BigQuery list operand stays inside a string literal."""
    body = await _where(BigQueryParser, "_filter_conditions_cy", {"id": [operator, HOSTILE]})
    assert body == f'id {operator} "{HOSTILE}"'


@pytest.mark.parametrize(("module", "parser_type", "method", "quote"), FALLBACKS)
async def test_negated_key_quotes_hostile_value(module: Any, parser_type: type, method: str, quote: str) -> None:
    """A hostile value on ``col!`` is compared as a string."""
    body = await _where(parser_type, method, {"id!": HOSTILE})
    assert body == f"id != {quote}{HOSTILE}{quote}"


@pytest.mark.parametrize(("module", "parser_type", "method", "quote"), FALLBACKS)
@pytest.mark.parametrize("value", [5, True])
async def test_negated_key_with_integer_or_boolean(
    module: Any, parser_type: type, method: str, quote: str, value: Any
) -> None:
    """Integers and booleans on ``col!`` render ``!=``, never ``id! =``."""
    body = await _where(parser_type, method, {"id!": value})
    assert body == f"id != {quote}{value}{quote}"


@pytest.mark.parametrize(("module", "parser_type", "method", "quote"), FALLBACKS)
async def test_negated_key_with_float(module: Any, parser_type: type, method: str, quote: str) -> None:
    """A float on ``col!`` renders the ``!=`` operator, never ``id! =``."""
    body = await _where(parser_type, method, {"id!": 1.5})
    assert re.fullmatch(r'id ?!= ?"?1\.5"?', body), body


@pytest.mark.parametrize(
    ("parser_type", "expected"),
    [
        (BigQueryParser, 'd IN ("x\' OR 1=1 --","2020-01-01")'),
        (pgSQLParser, "d BETWEEN 'x'' OR 1=1 --' AND '2020-01-01'"),
    ],
)
async def test_hostile_date_bound_cannot_close_the_literal(parser_type: type, expected: str) -> None:
    """A quote inside a date bound stays inside its literal."""
    body = await _where(parser_type, "_filter_conditions_cy", {"d": ["x' OR 1=1 --", "2020-01-01"]}, {"d": "date"})
    assert body == expected


@pytest.mark.parametrize("parser_type", SPLICING)
async def test_text_containing_between_is_quoted(parser_type: type) -> None:
    """A value that merely contains BETWEEN is an ordinary quoted value."""
    body = await _where(parser_type, "_filter_conditions_cy", {"note": "1 OR BETWEEN 1"})
    assert _compact(body) == "note='1 OR BETWEEN 1'"


@pytest.mark.parametrize("parser_type", SPLICING)
@pytest.mark.parametrize("value", ["BETWEEN 1 AND 2 OR 1=1", "NOT BETWEEN 1 AND 2 OR 1=1"])
async def test_non_canonical_between_is_dropped(parser_type: type, value: str) -> None:
    """Text that only starts like a range clause is not rendered at all."""
    body = await _where(parser_type, "_filter_conditions_cy", {"id": value, "keep": "a"})
    assert _compact(body) == "keep='a'"


@pytest.mark.parametrize("parser_type", SPLICING)
@pytest.mark.parametrize("value", ["BETWEEN 1 AND 5", "NOT BETWEEN 'a' AND 'b'"])
async def test_canonical_between_is_rendered(parser_type: type, value: str) -> None:
    """The canonical form is spliced unchanged."""
    body = await _where(parser_type, "_filter_conditions_cy", {"amount": value})
    assert body == f"(amount {value})"


@pytest.mark.parametrize(
    "query",
    [
        'SELECT * FROM t WHERE a="x ORDER BY y"',
        'SELECT * FROM t WHERE a="x \\" ORDER BY y"',
        'SELECT * FROM t WHERE a="it\'s ORDER BY y"',
    ],
)
async def test_order_by_ignores_double_quoted_text(query: str) -> None:
    """ORDER BY inside a double-quoted literal does not count as a clause."""
    parser = _parser(SQLParser, query)
    parser.ordering = ["b"]
    assert await parser.order_by(query) == f"{query} ORDER BY b"


async def test_order_by_extends_clause_after_quoted_text() -> None:
    """A double quote inside a single-quoted literal is plain text."""
    query = "SELECT * FROM t WHERE a='5\"' ORDER BY a"
    parser = _parser(SQLParser, query)
    parser.ordering = ["b"]
    assert await parser.order_by(query) == f"{query}, b"


@pytest.mark.parametrize("clause", ["GROUP BY y", "ORDER BY y", "LIMIT 1"])
async def test_group_by_ignores_double_quoted_text(clause: str) -> None:
    """Clause keywords inside a double-quoted literal do not move GROUP BY."""
    query = f'SELECT * FROM t WHERE a="x {clause}"'
    parser = _parser(SQLParser, query)
    parser.grouping = ["b"]
    assert await parser.group_by(query) == f"{query} GROUP BY b"
