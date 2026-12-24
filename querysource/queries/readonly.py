"""Read-only guard for ad-hoc SQL (FEAT-186)."""
from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from ..exceptions import ParserError, QueryNotAllowed
from ..semantic.dialects import DRIVER_DIALECTS, NON_SQL_DRIVERS

logging.getLogger("sqlglot").setLevel(logging.ERROR)

READONLY_DIALECTS: dict[str, str] = {
    **DRIVER_DIALECTS,
    "postgres": "postgres",
    "clickhouse": "clickhouse",
    "aioch": "clickhouse",
    "athena": "athena",
}
_CQL_DRIVERS: frozenset[str] = frozenset({"cassandra", "scylladb"})
UNCHECKED_DRIVERS: frozenset[str] = (NON_SQL_DRIVERS - _CQL_DRIVERS) | {
    "couchbase",
    "couchdb",
    "dynamodb",
    "memcached",
}
_WRITE_NODES = (exp.DDL, exp.DML, exp.Drop, exp.Alter, exp.TruncateTable, exp.Into, exp.Command)
_MYSQL_EXECUTABLE_COMMENT = re.compile(r"/\*M?!")
_CQL_ALLOW_FILTERING = re.compile(r"\s+ALLOW\s+FILTERING\s*;?\s*$", re.IGNORECASE)
# PostgreSQL also accepts the ANALYSE spelling.
_ANALYZE = re.compile(r"\bANALY[SZ]E\b", re.IGNORECASE)
# A "/*" inside a block comment: only the dialects below are known to nest comments.
_NESTED_COMMENT = re.compile(r"/\*(?:(?!\*/).)*?/\*", re.DOTALL)
_NESTING_DIALECTS: frozenset[str] = frozenset({"postgres", "tsql"})
_EXPLAIN_PREFIX = re.compile(
    r"\s*(?:\((?P<options>[^()]*)\)|VERBOSE\b|QUERY\s+PLAN\b)?(?P<rest>.*)",
    re.IGNORECASE | re.DOTALL,
)


def ensure_read_only(query: str | dict | None, driver: str) -> None:
    """Return None when every statement in ``query`` only reads.

    Drivers in ``UNCHECKED_DRIVERS`` are not checked. Drivers without a mapped
    dialect use sqlglot's default one.

    Args:
        query: The text exactly as it will be sent to the database.
        driver: The driver that will run it.

    Raises:
        QueryNotAllowed: A statement is not read-only (403).
        ParserError: Unparseable, empty or non-string SQL (400).
    """
    if driver in UNCHECKED_DRIVERS:
        return
    if not isinstance(query, str):
        raise ParserError("QS: the query must be a SQL string")
    dialect = READONLY_DIALECTS.get(driver)
    if dialect == "mysql" and _MYSQL_EXECUTABLE_COMMENT.search(query):
        raise QueryNotAllowed("QS: executable comments are not allowed")
    # sqlglot can read a nested comment as one comment where the database would not.
    if dialect not in _NESTING_DIALECTS and _NESTED_COMMENT.search(query):
        raise QueryNotAllowed("QS: nested comments are not allowed")
    text = _CQL_ALLOW_FILTERING.sub("", query) if driver in _CQL_DRIVERS else query
    for statement in _parse(text, dialect):
        _check_statement(statement, dialect)


def _parse(text: str, dialect: str | None) -> list[exp.Expression]:
    """Parse ``text``; raise ParserError when it is invalid or has no statement."""
    try:
        parsed = sqlglot.parse(text, read=dialect)
    except (SqlglotError, ValueError, RecursionError) as ex:
        errors = getattr(ex, "errors", None)
        where = " (line {line}, col {col})".format(**errors[0]) if errors else ""
        raise ParserError(f"QS: cannot parse the query{where}") from ex
    statements = [node for node in parsed if node is not None and not isinstance(node, exp.Semicolon)]
    if not statements:
        raise ParserError("QS: the query is empty")
    return statements


def _check_statement(statement: exp.Expression, dialect: str | None) -> None:
    """Raise QueryNotAllowed unless ``statement`` is in the spec's allowed table."""
    if isinstance(statement, exp.Command):
        name = statement.name.upper()
        if name == "SHOW":
            return
        if name == "EXPLAIN":
            _check_explain(statement.text("expression"), dialect)
            return
        raise _not_allowed(name)
    if not isinstance(statement, (exp.Query, exp.Show, exp.Describe)):
        raise _not_allowed(statement.key.upper())
    if isinstance(statement, exp.Describe):
        style = statement.args.get("style")
        if style and _ANALYZE.search(str(style)):
            raise _not_allowed("EXPLAIN ANALYZE")
    for node in statement.walk():
        if isinstance(node, _WRITE_NODES):
            raise _not_allowed(node.key.upper())


def _check_explain(text: str, dialect: str | None) -> None:
    """Check the text after EXPLAIN: no ANALYZE, and only queries inside."""
    match = _EXPLAIN_PREFIX.match(text)
    options = match["options"] if match else None
    rest = match["rest"] if match else text
    if (options and _ANALYZE.search(options)) or _ANALYZE.match(rest.lstrip()):
        raise _not_allowed("EXPLAIN ANALYZE")
    statements = _parse(rest, dialect)
    for statement in statements:
        if not isinstance(statement, exp.Query):
            raise _not_allowed(statement.key.upper())
        _check_statement(statement, dialect)


def _not_allowed(kind: str) -> QueryNotAllowed:
    """Build the 403 error for a statement type."""
    return QueryNotAllowed(f"QS: {kind} is not allowed; only read-only statements can run here")
