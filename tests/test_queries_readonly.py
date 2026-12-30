"""Tests for the read-only SQL guard."""

import time

import pytest
import sqlglot

from querysource import conf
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
    assert ensure_read_only("not SQL", "redis") is None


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
def test_rejects_nested_comments(driver: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A database that does not nest comments would run the DROP."""
    monkeypatch.setattr(conf, "QS_READONLY_ANSI_DRIVERS", frozenset({"jdbc", "odbc", "sa", "snowflake"}))
    with pytest.raises(QueryNotAllowed, match="nested comments"):
        ensure_read_only(_NESTED, driver)


@pytest.mark.parametrize("driver", ["pg", "sqlserver"])
def test_allows_nested_comments_where_they_nest(driver: str) -> None:
    """PostgreSQL and T-SQL read the whole tail as one comment."""
    assert ensure_read_only(_NESTED, driver) is None


@pytest.mark.parametrize("driver", ["sqlserver", "mssql"])
@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM t EXEC('DROP TABLE t; COMMIT')",
        "WITH x AS (SELECT 1 a) SELECT * FROM x EXEC('ALTER TABLE t ADD c int')",
        "SELECT 1 FROM t EXECUTE('DROP TABLE t')",
        "SELECT * FROM t SHUTDOWN",
        "SELECT * FROM t COMMIT",
        "SELECT 0x1SHUTDOWN",
        "SELECT 1 --x\r SHUTDOWN",
    ],
)
def test_rejects_tsql_without_semicolon(query: str, driver: str) -> None:
    """T-SQL runs a second statement with no ";" before it."""
    with pytest.raises((QueryNotAllowed, ParserError)):
        ensure_read_only(query, driver)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 'DROP TABLE t', N'exec' AS [set] FROM [use] -- shutdown",
        "SELECT a FROM t ORDER BY a OFFSET 0 ROWS FETCH NEXT 5 ROWS ONLY",
        "SELECT CASE WHEN a > 1.5e3 THEN 0x1F ELSE $2 END FROM t",
    ],
)
def test_allows_tsql_reads(query: str) -> None:
    """Literals, quoted names, comments and ordinary clauses are not statement words."""
    assert ensure_read_only(query, "sqlserver") is None


@pytest.mark.parametrize(
    ("query", "driver"),
    [
        ("SELECT 1 /*!50000 ; DROP TABLE t */", "mysqlclient"),
        ("SELECT 1 --1; DROP TABLE t", "mysqlclient"),
        ("SELECT [']; DROP TABLE t; --']", "mssql"),
        ('EXPLAIN (U&"analyz\\0065") SELECT 1', "pg"),
    ],
)
def test_review_bypasses(query: str, driver: str) -> None:
    """Configured driver names get their dialect; escaped EXPLAIN options are refused.

    On T-SQL "[']" is a complete bracketed name, so the DROP after it would run.
    """
    with pytest.raises(QueryNotAllowed):
        ensure_read_only(query, driver)


@pytest.mark.parametrize("driver", ["jdbc", "odbc", "sa", "made_up"])
def test_unmapped_driver_is_refused(driver: str) -> None:
    """A driver with an unknown dialect is refused, even for a plain read."""
    with pytest.raises(QueryNotAllowed) as caught:
        ensure_read_only("SELECT 1", driver)
    assert caught.value.code == 403


@pytest.mark.parametrize("comment", ["/*!50000 INTO OUTFILE '/tmp/x' */", "/*M! INTO OUTFILE '/tmp/x' */"])
def test_operator_can_accept_a_driver(comment: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A listed driver is parsed; an executable comment is still refused."""
    monkeypatch.setattr(conf, "QS_READONLY_ANSI_DRIVERS", frozenset({"jdbc"}))
    assert ensure_read_only("SELECT 1", "jdbc") is None
    assert ensure_read_only("SELECT 1", "JDBC") is None
    with pytest.raises(QueryNotAllowed, match="DROP"):
        ensure_read_only("DROP TABLE t", "jdbc")
    with pytest.raises(QueryNotAllowed, match="executable comments"):
        ensure_read_only(f"SELECT 1 {comment}", "jdbc")


def test_cockroachdb_is_postgres() -> None:
    """CockroachDB is parsed with the PostgreSQL dialect."""
    assert ensure_read_only("SELECT 1::text", "cockroachdb") is None


@pytest.mark.parametrize("driver", ["memcache", "memcached"])
def test_memcache_drivers_are_unchecked(driver: str) -> None:
    """Both spellings of the memcache driver skip SQL parsing."""
    assert ensure_read_only("get key", driver) is None


def test_explain_parenthesised_statement() -> None:
    """Parentheses with nothing after them are the statement, not an option list."""
    assert ensure_read_only("EXPLAIN (SELECT 1)", "pg") is None
    with pytest.raises(QueryNotAllowed, match="EXPLAIN ANALYZE"):
        ensure_read_only("EXPLAIN (ANALYZE) SELECT 1", "pg")
    # sqlglot cannot parse "(DELETE FROM t)", so it is refused as unparseable.
    with pytest.raises(ParserError):
        ensure_read_only("EXPLAIN (DELETE FROM t)", "pg")


@pytest.mark.parametrize("tail", ["x", "ALLOW FILTERING;"])
def test_cql_allow_filtering_is_linear(tail: str) -> None:
    """A long whitespace run is scanned once."""
    query = "SELECT * FROM users" + " " * 200_000 + tail
    started = time.monotonic()
    assert ensure_read_only(query, "cassandra") is None
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(("method", "driver"), [("parse", "pg"), ("tokenize", "sqlserver")])
def test_unexpected_parser_error_is_a_parser_error(
    method: str, driver: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any exception raised by sqlglot answers ParserError."""

    def boom(*args, **kwargs):
        raise KeyError("boom")

    if method == "parse":
        monkeypatch.setattr(sqlglot, "parse", boom)
    else:
        # The parser tokenizes too, so parse first and let only the word check reach the patch.
        statements = sqlglot.parse("SELECT 1", read="tsql")
        monkeypatch.setattr(sqlglot, "parse", lambda *args, **kwargs: statements)
        monkeypatch.setattr(sqlglot.Dialect, "tokenize", boom)
    with pytest.raises(ParserError) as caught:
        ensure_read_only("SELECT 1", driver)
    assert caught.value.code == 400


def test_rethink_is_refused() -> None:
    """The discontinued driver is no longer an unchecked one."""
    with pytest.raises(QueryNotAllowed):
        ensure_read_only("r.table('users')", "rethink")


@pytest.mark.parametrize("tail", [" -- why", " /* why */", ";", " ; -- why"])
def test_explain_parenthesised_statement_with_trailer(tail: str) -> None:
    """A comment or ";" after the parentheses does not turn them into options."""
    assert ensure_read_only(f"EXPLAIN (SELECT 1){tail}", "pg") is None


@pytest.mark.parametrize("operator", ["$where", "$function", "$accumulator"])
@pytest.mark.parametrize("driver", ["mongo", "documentdb"])
def test_mongo_server_javascript_is_refused(driver: str, operator: str) -> None:
    """JavaScript operators are refused at any depth."""
    query = {"collection": "c", "filter": {"$or": [{"a": 1}, {operator: "sleep(1)"}]}}
    with pytest.raises(QueryNotAllowed, match="JavaScript"):
        ensure_read_only(query, driver)


def test_explain_quoted_semicolon_is_not_a_trailer() -> None:
    """A string holding ";" is not a statement separator."""
    with pytest.raises((QueryNotAllowed, ParserError)):
        ensure_read_only("EXPLAIN (SELECT 1) ';'", "pg")
