"""Tables that only their own API may write to (FEAT-185).

The SQL check is a conservative text match, not a parser: it can reject a harmless statement, and it
cannot see writes hidden in database functions, views or dynamic SQL.
"""
from __future__ import annotations

import logging
import re

from querysource.exceptions import QueryException

logger = logging.getLogger(__name__)

PROTECTED_TABLES: frozenset[tuple[str, str]] = frozenset({("public", "datasources")})

_WRITE_RE = re.compile(
    r"\b(?:insert|update|delete|merge|into|truncate|alter|drop|copy|create|grant|revoke|do|call|execute)\b",
    re.IGNORECASE,
)
_NAMES = "|".join(sorted(re.escape(table) for _, table in PROTECTED_TABLES))
# U&"..." identifiers can spell a name with escapes, so they are treated as a possible match.
_TARGET_RE = re.compile(rf'\b(?:{_NAMES})\b|\bu&"', re.IGNORECASE)
# Names reach DDL unquoted, so only identifier characters pass: a space, comma or "*" would let
# "datasources CASCADE" or "x, public.datasources" slip past an exact-name comparison.
_PLAIN_NAME_RE = re.compile(r"(?:[\w$]|-(?!-))*")


class ProtectedTableError(QueryException):
    """Write to a protected table rejected."""

    default_code = 403


def _reject(source: str, table: str) -> None:
    """Log the rejection and raise; never include the SQL text.

    Args:
        source: Component name used in the log and the message.
        table: Rejected target name.

    Raises:
        ProtectedTableError: always.
    """
    logger.warning("Protected table write rejected: source=%r table=%r", source, table)
    raise ProtectedTableError(f"{source}: writing to protected table {table!r} is not allowed.")


def ensure_table_writable(schema: str | None, table: str, *, source: str) -> None:
    """Reject a structured write target. Logs a WARNING and raises ProtectedTableError.

    Args:
        schema: Target schema; empty means ``public``.
        table: Target table; may itself be qualified.
        source: Component name used in the log and the message.

    Raises:
        ProtectedTableError: the target is protected, or a name part is unsafe to interpolate.
    """
    qualified = f"{(schema or '').strip() or 'public'}.{table}"
    parts = [part.strip().strip('"').lower() for part in qualified.split(".")]
    if not all(_PLAIN_NAME_RE.fullmatch(part) for part in parts) or tuple(parts[-2:]) in PROTECTED_TABLES:
        _reject(source, ".".join(parts))


def ensure_sql_writable(sql: object, *, source: str) -> None:
    """Reject SQL that may write to a protected table; non-str values are ignored.

    Logs a WARNING and raises ProtectedTableError.

    Args:
        sql: SQL text to check; any other type is ignored.
        source: Component name used in the log and the message.

    Raises:
        ProtectedTableError: the text has a write keyword and names a protected table.
    """
    if isinstance(sql, str) and _WRITE_RE.search(sql) and _TARGET_RE.search(sql):
        _reject(source, "public.datasources")
