"""Tests for the read-only SQL guard."""

import pytest

from querysource.exceptions import ParserError, QueryNotAllowed
from querysource.queries.readonly import ensure_read_only


@pytest.mark.parametrize(
    ("query", "driver"),
    [
        ("SELECT 1", "pg"),
        ("SELECT 1; -- end", "pg"),
        ("SELECT 1; SELECT 2", "pg"),
        ("WITH x AS (SELECT 1) SELECT * FROM x", "pg"),
        ("SELECT 1 UNION SELECT 2", "pg"),
        ("SHOW x", "pg"),
        ("EXPLAIN SELECT 1", "pg"),
        ("EXPLAIN (FORMAT JSON) SELECT 1", "pg"),
        ("EXPLAIN VERBOSE SELECT 1", "pg"),
        ("SELECT 'DROP TABLE t'", "pg"),
        ("SELECT $1", "pg"),
        ("SELECT %s", "pg"),
        ("SHOW TABLES", "mysql"),
        ("DESCRIBE t", "mysql"),
        ("EXPLAIN SELECT 1", "mysql"),
        ("SELECT TOP 5 * FROM [a].[b] WITH (NOLOCK)", "sqlserver"),
        ("EXPLAIN QUERY PLAN SELECT 1", "sqlite"),
    ],
)
def test_allows_reads(query: str, driver: str) -> None:
    """Accepted read-only statements pass unchanged."""
    assert ensure_read_only(query, driver) is None


@pytest.mark.parametrize(
    ("query", "driver"),
    [
        ("DROP TABLE t", "pg"),
        ("drop/**/table t", "pg"),
        ("ALTER TABLE t ADD x INT", "pg"),
        ("ALTER SYSTEM SET x = 1", "pg"),
        ("TRUNCATE t", "pg"),
        ("DELETE FROM t", "pg"),
        ("UPDATE t SET x = 1", "pg"),
        ("INSERT INTO t VALUES (1)", "pg"),
        ("MERGE INTO t USING x ON 1 = 1 WHEN MATCHED THEN UPDATE SET x = 1", "pg"),
        ("CREATE TABLE t (x INT)", "pg"),
        ("GRANT SELECT ON t TO x", "pg"),
        ("COPY t FROM stdin", "pg"),
        ("SET x = 1", "pg"),
        ("VACUUM", "pg"),
        ("CALL x()", "pg"),
        ("DO $$ BEGIN END $$", "pg"),
        ("PREPARE x AS SELECT 1", "pg"),
        ("SELECT 1; DROP TABLE t", "pg"),
        ("WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d", "pg"),
        ("SELECT * INTO x FROM t", "pg"),
        ("EXPLAIN ANALYZE SELECT 1", "pg"),
        ("EXPLAIN (ANALYZE, BUFFERS) SELECT 1", "pg"),
        ("EXPLAIN DROP TABLE t", "pg"),
        ("EXEC('...')", "sqlserver"),
        ("sp_executesql", "sqlserver"),
        ("IF 1 = 1 DROP TABLE t", "sqlserver"),
        ("EXECUTE IMMEDIATE x", "bigquery"),
        ('EXPORT DATA OPTIONS(uri="gs://bucket/file") AS SELECT 1', "bigquery"),
        ("ATTACH DATABASE x AS y", "sqlite"),
        ("PRAGMA x", "sqlite"),
    ],
)
def test_rejects_non_reads(query: str, driver: str) -> None:
    """Every write or unsupported statement is rejected with HTTP 403."""
    with pytest.raises(QueryNotAllowed) as caught:
        ensure_read_only(query, driver)
    assert caught.value.code == 403


@pytest.mark.parametrize(
    "query",
    [
        "",
        "-- comment only",
        "SELECT (",
        "SELECT '",
        "(" * 3000 + "1" + ")" * 3000,
        {"query": "SELECT 1"},
    ],
)
def test_rejects_unparseable(query: str | dict) -> None:
    """Empty, malformed and non-string SQL raises a clean 400 error."""
    with pytest.raises(ParserError) as caught:
        ensure_read_only(query, "pg")
    assert caught.value.code == 400


@pytest.mark.parametrize("driver", ["mysql", "mariadb"])
@pytest.mark.parametrize("query", ["/*!50000 DROP TABLE t */", "/*M! DROP TABLE t */"])
def test_mysql_executable_comments(query: str, driver: str) -> None:
    """Executable MySQL comments are rejected before sqlglot discards them."""
    with pytest.raises(QueryNotAllowed) as caught:
        ensure_read_only(query, driver)
    assert caught.value.code == 403


def test_cql() -> None:
    """CQL filtering is accepted, while CQL DDL is rejected."""
    assert ensure_read_only("SELECT * FROM users WHERE id = 1 ALLOW FILTERING", "cassandra") is None
    with pytest.raises(QueryNotAllowed):
        ensure_read_only("DROP KEYSPACE k", "cassandra")


def test_unchecked_drivers() -> None:
    """Non-SQL drivers bypass SQL parsing, including non-string payloads."""
    assert ensure_read_only({"query": "DROP TABLE t"}, "mongo") is None
    assert ensure_read_only("not SQL", "rethink") is None


def test_parser_message_is_clean() -> None:
    """Parser errors do not expose terminal escapes or the submitted SQL."""
    query = "SELECT (secret value"
    with pytest.raises(ParserError) as caught:
        ensure_read_only(query, "pg")
    assert "\\x1b" not in caught.value.message
    assert query not in caught.value.message


@pytest.mark.parametrize("query", ["EXPLAIN (ANALYSE) SELECT 1", "EXPLAIN (ANALYSE, BUFFERS) SELECT 1"])
def test_rejects_british_analyse(query: str) -> None:
    """PostgreSQL's ANALYSE spelling runs the statement, so it is rejected too."""
    with pytest.raises(QueryNotAllowed):
        ensure_read_only(query, "pg")


_NESTED = "SELECT 1 /* /* */ ; DROP TABLE t; -- */"


@pytest.mark.parametrize("driver", ["jdbc", "odbc", "sa", "snowflake", "mysql", "sqlite"])
def test_rejects_nested_comments(driver: str) -> None:
    """A database that does not nest comments would run the DROP."""
    with pytest.raises(QueryNotAllowed):
        ensure_read_only(_NESTED, driver)


@pytest.mark.parametrize("driver", ["pg", "sqlserver"])
def test_allows_nested_comments_where_they_nest(driver: str) -> None:
    """PostgreSQL and T-SQL read the whole tail as one comment."""
    assert ensure_read_only(_NESTED, driver) is None
