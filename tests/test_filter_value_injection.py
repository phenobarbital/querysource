"""FEAT-191: filter values reach SQL only as data (compiled Rust builders)."""
from __future__ import annotations

import pytest

from querysource.parsers import bigquery, pgsql, sql, sqlserver

SQL = "SELECT * FROM t {where_cond}"
HOSTILE = "0 OR 1=1 --"
QUOTED_HOSTILE = '0"\\ OR 1=1 --'
pytestmark = pytest.mark.skipif(
    not all((bigquery.HAS_RUST, pgsql.HAS_RUST, sql.HAS_RUST, sqlserver.HAS_RUST)),
    reason="Rust extension not available",
)


@pytest.mark.parametrize("operator", ["<", ">", ">=", "<=", "<>", "!="])
def test_bigquery_list_operand_is_quoted(operator: str) -> None:
    """The operand of an operator list is a string literal."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"id": [operator, HOSTILE]}, {})
    assert out == f'SELECT * FROM t  WHERE id {operator} "{HOSTILE}"'


@pytest.mark.parametrize("operator", ["IS", "IS NOT"])
@pytest.mark.parametrize("value", ["null", "NULL", "true", "false"])
def test_bigquery_is_accepts_only_boolean_and_null_literals(operator: str, value: str) -> None:
    """IS and IS NOT accept the three BigQuery keyword literals."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"id": [operator, value]}, {})
    assert out == f"SELECT * FROM t  WHERE id {operator} {value.upper()}"


@pytest.mark.parametrize("operator", ["IS", "IS NOT"])
def test_bigquery_is_drops_hostile_operand(operator: str) -> None:
    """An arbitrary IS operand is discarded instead of being interpolated."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"id": [operator, HOSTILE]}, {})
    assert out == "SELECT * FROM t "


@pytest.mark.parametrize("value", [HOSTILE, f"!{HOSTILE}"])
def test_bigquery_negated_scalar_is_one_literal(value: str) -> None:
    """A negated BigQuery scalar keeps the whole value inside one literal."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"id!": value}, {})
    assert out == f'SELECT * FROM t  WHERE id != "{value}"'


def test_bigquery_negated_dotted_json_scalar_uses_base_expression() -> None:
    """A dotted JSON key drops its suffix before building the negated expression."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"meta.region!": HOSTILE}, {})
    assert out == f'''SELECT * FROM t  WHERE JSON_VALUE(meta, '$.region') != "{HOSTILE}"'''


@pytest.mark.parametrize("key, operator", [("d", "BETWEEN"), ("d!", "NOT BETWEEN")])
def test_bigquery_date_bounds_are_quoted(key: str, operator: str) -> None:
    """Date bounds cannot terminate their BigQuery literals."""
    out = bigquery._rs.bq_filter_conditions(
        SQL, {key: [QUOTED_HOSTILE, "2025-01-01"]}, {"d": "date"}
    )
    escaped = QUOTED_HOSTILE.replace("\\", "\\\\").replace('"', '\\"')
    assert out == f'SELECT * FROM t  WHERE d {operator} "{escaped}" AND "2025-01-01"'


@pytest.mark.parametrize(
    ("module_function", "value"),
    [
        ("bq_filter_conditions", 5),
        ("bq_filter_conditions", 1.5),
        ("bq_filter_conditions", True),
        ("bq_filter_conditions", False),
        ("pgsql_filter_conditions", 5),
        ("pgsql_filter_conditions", 1.5),
        ("pgsql_filter_conditions", True),
        ("pgsql_filter_conditions", False),
        ("filter_conditions", 5),
        ("filter_conditions", 1.5),
        ("filter_conditions", True),
        ("filter_conditions", False),
        ("mssql_filter_conditions", 5),
        ("mssql_filter_conditions", 1.5),
        ("mssql_filter_conditions", True),
        ("mssql_filter_conditions", False),
        ("cql_filter_conditions", 5),
        ("cql_filter_conditions", 1.5),
        ("cql_filter_conditions", True),
        ("cql_filter_conditions", False),
        ("soql_filter_conditions", 5),
        ("soql_filter_conditions", 1.5),
        ("soql_filter_conditions", True),
        ("soql_filter_conditions", False),
    ],
)
def test_negated_typed_scalars_use_base_key(module_function: str, value: object) -> None:
    """Every Rust dialect renders typed negation against the base column."""
    module = bigquery if module_function == "bq_filter_conditions" else sqlserver
    if module_function == "pgsql_filter_conditions":
        module = pgsql
    if module_function == "filter_conditions":
        module = sql
    out = getattr(module._rs, module_function)(SQL, {"id!": value}, {})
    assert "id!" not in out
    assert "id !=" in out


@pytest.mark.parametrize(
    ("method", "query", "expected"),
    [
        ("group_by", 'SELECT "GROUP BY x" AS lit FROM t', 'SELECT "GROUP BY x" AS lit FROM t GROUP BY a'),
        ("order_by", 'SELECT "ORDER BY x" AS lit FROM t', 'SELECT "ORDER BY x" AS lit FROM t ORDER BY a'),
        ("limiting", 'SELECT "LIMIT x" AS lit FROM t', 'SELECT "LIMIT x" AS lit FROM t LIMIT 5'),
        (
            "order_by",
            r'SELECT "a\" ORDER BY b" AS lit FROM t',
            r'SELECT "a\" ORDER BY b" AS lit FROM t ORDER BY a',
        ),
    ],
)
def test_sql_clause_search_ignores_double_quoted_literals(
    method: str, query: str, expected: str
) -> None:
    """Clause keywords inside double-quoted text are not treated as clauses."""
    if method == "group_by":
        out = sql._rs.group_by(query, ["a"])
    elif method == "order_by":
        out = sql._rs.order_by(query, ["a"])
    else:
        out = sql._rs.limiting(query, "5", "")
    assert out == expected


def test_legitimate_bigquery_list_operand_stays_numeric() -> None:
    """Numeric BigQuery comparison operands remain bare for strict typing."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"id": [">", 5]}, {})
    assert out == "SELECT * FROM t  WHERE id > 5"


def test_sql_comparison_dict_uses_non_string_scalar_text() -> None:
    """Integer comparison operands never silently become empty strings."""
    out = sql._rs.filter_conditions(SQL, {"x": {">": 1, "<": 9}}, {})
    assert out == "SELECT * FROM t  WHERE (x > 1 AND x < 9)"


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 'x ORDER BY y' AS lit FROM t",
        'SELECT "it\'s ORDER BY" AS lit FROM t',
        "SELECT 'say \"ORDER BY' AS lit FROM t",
    ],
)
def test_order_by_ignores_keywords_inside_both_quote_styles(query: str) -> None:
    """ORDER BY text inside quoted literals is not treated as a real clause."""
    assert sql._rs.order_by(query, ["a"]) == f"{query} ORDER BY a"


def test_order_by_extends_the_real_outer_clause() -> None:
    """A real outer ORDER BY is extended instead of duplicated."""
    query = "SELECT * FROM t ORDER BY b"
    assert sql._rs.order_by(query, ["a"]) == "SELECT * FROM t ORDER BY b, a"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("null", "a IS NOT NULL"), ("!null", "a IS NULL")],
)
def test_bigquery_negated_null_is_inverted(value: str, expected: str) -> None:
    """A negated key inverts a null check."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"a!": value}, {})
    assert out == f"SELECT * FROM t  WHERE {expected}"


@pytest.mark.parametrize("value", [["<", 5], {">": 5}, "BETWEEN 1 AND 5"])
def test_bigquery_unsupported_negation_is_not_dropped(value: object) -> None:
    """A negation that cannot be rendered stays invalid SQL, never the opposite condition."""
    out = bigquery._rs.bq_filter_conditions(SQL, {"a!": value}, {})
    assert "a!" in out


@pytest.mark.parametrize(
    "function", ["mssql_filter_conditions", "cql_filter_conditions", "soql_filter_conditions"]
)
def test_negated_dotted_scalar_uses_base_key(function: str) -> None:
    """A dotted key drops its negation suffix too."""
    out = getattr(sqlserver._rs, function)(SQL, {"a.b!": 5}, {})
    assert "a.b != 5" in out
