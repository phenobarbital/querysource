"""Read-only guard for ad-hoc SQL (FEAT-186)."""
from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from .. import conf
from ..exceptions import ParserError, QueryNotAllowed
from ..semantic.dialects import DRIVER_DIALECTS, NON_SQL_DRIVERS

logging.getLogger("sqlglot").setLevel(logging.ERROR)

READONLY_DIALECTS: dict[str, str] = {
    **DRIVER_DIALECTS,
    "postgres": "postgres",
    "cockroachdb": "postgres",
    "clickhouse": "clickhouse",
    "aioch": "clickhouse",
    "athena": "athena",
    # asyncdb driver names a datasource can be configured with (MSSQL_DRIVER, MYSQL_DRIVER).
    "mssql": "tsql",
    "mysqlclient": "mysql",
}
_CQL_DRIVERS: frozenset[str] = frozenset({"cassandra", "scylladb"})
UNCHECKED_DRIVERS: frozenset[str] = (NON_SQL_DRIVERS - _CQL_DRIVERS) | {
    "couchbase",
    "couchdb",
    "dynamodb",
    "memcache",
    "memcached",
}
MONGO_DRIVERS: frozenset[str] = frozenset({"mongo", "documentdb"})
# Operators that run JavaScript on the MongoDB server.
_MONGO_JAVASCRIPT: frozenset[str] = frozenset({"$where", "$function", "$accumulator"})
_WRITE_NODES = (exp.DDL, exp.DML, exp.Drop, exp.Alter, exp.TruncateTable, exp.Into, exp.Command)
_MYSQL_EXECUTABLE_COMMENT = re.compile(r"/\*M?!")
# PostgreSQL also accepts the ANALYSE spelling.
_ANALYZE = re.compile(r"\bANALY[SZ]E\b", re.IGNORECASE)
# A "/*" inside a block comment: only the dialects below are known to nest comments.
_NESTED_COMMENT = re.compile(r"/\*(?:(?!\*/).)*?/\*", re.DOTALL)
_NESTING_DIALECTS: frozenset[str] = frozenset({"postgres", "tsql"})
# T-SQL needs no ";" between statements, and sqlglot can read the next one as an alias
# ("FROM t EXEC('...')"). These words must not appear unquoted in a read.
_TSQL_STATEMENT_WORDS: frozenset[str] = frozenset(
    """ADD ALTER BACKUP BEGIN BREAK BULK CHECKPOINT CLOSE COMMIT CONTINUE CONVERSATION CREATE DBCC
    DEALLOCATE DECLARE DELETE DENY DROP DUMP EXEC EXECUTE GOTO GRANT IF INSERT INTO KILL LOAD MERGE OPEN
    PRINT RAISERROR READTEXT RECEIVE RECONFIGURE RESTORE RETURN REVERT REVOKE ROLLBACK SAVE SET SETUSER
    SHUTDOWN TRIGGER TRUNCATE UPDATE UPDATETEXT USE WAITFOR WHILE WRITETEXT""".split()
)
_TSQL_NUMBER = re.compile(r"\$?(?:0x[0-9a-f]*|(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)", re.IGNORECASE)
_EXPLAIN_PREFIX = re.compile(
    r"\s*(?:\((?P<options>[^()]*)\)|VERBOSE\b|QUERY\s+PLAN\b)?(?P<rest>.*)",
    re.IGNORECASE | re.DOTALL,
)


def ensure_read_only(query: str | dict | None, driver: str) -> None:
    """Return None when every statement in ``query`` only reads.

    MongoDB requests are refused when they carry server-side JavaScript. Other
    drivers in ``UNCHECKED_DRIVERS`` are not checked. Drivers without a mapped
    dialect are refused, unless they are CQL drivers or listed in
    ``conf.QS_READONLY_ANSI_DRIVERS``; those use sqlglot's default dialect.

    Args:
        query: The text exactly as it will be sent to the database.
        driver: The driver that will run it.

    Raises:
        QueryNotAllowed: A statement is not read-only, or the driver cannot be checked (403).
        ParserError: Unparseable, empty or non-string SQL (400).
    """
    if driver in MONGO_DRIVERS:
        _check_mongo(query)
    if driver in UNCHECKED_DRIVERS:
        return
    if not isinstance(query, str):
        raise ParserError("QS: the query must be a SQL string")
    dialect = READONLY_DIALECTS.get(driver)
    if dialect is None and driver not in _CQL_DRIVERS and driver.lower() not in conf.QS_READONLY_ANSI_DRIVERS:
        raise QueryNotAllowed(
            "QS: read-only checks are not available for this driver; an operator can accept it in "
            "QS_READONLY_ANSI_DRIVERS when its database user is read-only"
        )
    # A driver accepted by the operator may be a MySQL server, which runs these comments.
    if dialect in (None, "mysql") and driver not in _CQL_DRIVERS and _MYSQL_EXECUTABLE_COMMENT.search(query):
        raise QueryNotAllowed("QS: executable comments are not allowed")
    # sqlglot can read a nested comment as one comment where the database would not.
    if dialect not in _NESTING_DIALECTS and _NESTED_COMMENT.search(query):
        raise QueryNotAllowed("QS: nested comments are not allowed")
    text = _strip_allow_filtering(query) if driver in _CQL_DRIVERS else query
    for statement in _parse(text, dialect):
        _check_statement(statement, dialect)
    if dialect == "tsql":
        _check_tsql_words(query)


def _check_mongo(value: object) -> None:
    """Refuse server-side JavaScript operators at any depth of a MongoDB request."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if _MONGO_JAVASCRIPT.intersection(item):
                raise QueryNotAllowed("QS: server-side JavaScript is not allowed")
            pending.extend(item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend(item)


def _is_blank(text: str, dialect: str | None) -> bool:
    """Return True when ``text`` holds nothing but whitespace, comments and ``;``."""
    try:
        tokens = sqlglot.Dialect.get_or_raise(dialect).tokenize(text)
    except Exception as ex:  # any sqlglot failure must end in a refusal
        raise ParserError("QS: cannot parse the query") from ex
    return all(token.token_type == TokenType.SEMICOLON for token in tokens)


def _strip_allow_filtering(query: str) -> str:
    """Drop a trailing CQL ``ALLOW FILTERING`` (and ``;``) in linear time."""
    words = query.rstrip().removesuffix(";").rsplit(maxsplit=2)
    if len(words) == 3 and (words[1].upper(), words[2].upper()) == ("ALLOW", "FILTERING"):
        return words[0]
    return query


def _parse(text: str, dialect: str | None) -> list[exp.Expression]:
    """Parse ``text``; raise ParserError when it is invalid or has no statement."""
    try:
        parsed = sqlglot.parse(text, read=dialect)
    except Exception as ex:  # any sqlglot failure must end in a refusal
        errors = getattr(ex, "errors", None) if isinstance(ex, SqlglotError) else None
        where = " (line {line}, col {col})".format(**errors[0]) if errors else ""
        raise ParserError(f"QS: cannot parse the query{where}") from ex
    statements = [node for node in parsed if node is not None and not isinstance(node, exp.Semicolon)]
    if not statements:
        raise ParserError("QS: the query is empty")
    return statements


def _check_tsql_words(query: str) -> None:
    """Reject a T-SQL statement word written outside literals, quoted names and comments.

    A token that starts like a number but is not one ("1EXEC", "0x1SHUTDOWN") is
    rejected too, because SQL Server splits it into a literal and a word.
    """
    try:
        tokens = sqlglot.Dialect.get_or_raise("tsql").tokenize(query)
    except Exception as ex:  # any sqlglot failure must end in a refusal
        raise ParserError("QS: cannot parse the query") from ex
    for token in tokens:
        raw = query[token.start : token.end + 1]
        if raw.startswith(("'", '"', "[")) or raw[:2].upper() == "N'":
            continue
        if (raw[0].isdigit() or raw[0] == "$") and not _TSQL_NUMBER.fullmatch(raw):
            raise _not_allowed("a number joined to a word")
        for word in raw.upper().split():
            if word in _TSQL_STATEMENT_WORDS:
                raise _not_allowed(word)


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
    # "EXPLAIN (SELECT 1)": with nothing after them, the parentheses are the statement.
    if options is not None and _is_blank(rest, dialect):
        options, rest = None, f"({options})"
    if (options and _ANALYZE.search(options)) or _ANALYZE.match(rest.lstrip()):
        raise _not_allowed("EXPLAIN ANALYZE")
    # U&"..." spells an option name with escapes, which would hide ANALYZE.
    if options and "&" in options:
        raise _not_allowed("EXPLAIN with escaped option names")
    statements = _parse(rest, dialect)
    for statement in statements:
        if not isinstance(statement, exp.Query):
            raise _not_allowed(statement.key.upper())
        _check_statement(statement, dialect)


def _not_allowed(kind: str) -> QueryNotAllowed:
    """Build the 403 error for a statement type."""
    return QueryNotAllowed(f"QS: {kind} is not allowed; only read-only statements can run here")
