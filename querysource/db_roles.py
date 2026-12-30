"""PostgreSQL users per QuerySource function (FEAT-187).

Each role may have its own user and password. Host, port and database always come from the
family the role falls back to (``DB*`` or ``PG_*``). An unset role uses today's DSN.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from urllib.parse import quote

from querysource import conf


class DBRole(str, Enum):
    """QuerySource functions that can connect with their own PostgreSQL user."""

    DATASOURCES = "datasources"
    MANAGEMENT = "management"
    EXECUTOR = "executor"
    MULTI_READ = "multiquery"
    MULTI_WRITE = "multiquery_write"


# Role -> prefix of its variables (<prefix>_USER, <prefix>_PWD).
_PREFIXES: dict[DBRole, str] = {
    DBRole.DATASOURCES: "QS_DATASOURCES",
    DBRole.MANAGEMENT: "QS_MANAGEMENT",
    DBRole.EXECUTOR: "QS_EXECUTOR",
    DBRole.MULTI_READ: "QS_MULTIQUERY",
    DBRole.MULTI_WRITE: "QS_MULTIQUERY_WRITE",
}
# Roles that fall back to the read-only PG_* user; the others fall back to DB*.
_READ_ONLY: frozenset[DBRole] = frozenset({DBRole.EXECUTOR, DBRole.MULTI_READ})


@dataclass(frozen=True, slots=True)
class RoleCredentials:
    """Explicitly configured PostgreSQL user of a role."""

    role: DBRole
    user: str
    password: str = field(repr=False)
    host: str
    port: int | str
    database: str

    def _url(self, scheme: str) -> str:
        """Build a URL with user and password percent-encoded."""
        return postgres_url(scheme, self.user, self.password, self.host, self.port, self.database)

    @property
    def dsn(self) -> str:
        """asyncpg DSN (postgres://), with user and password percent-encoded."""
        return self._url("postgres")

    @property
    def sqlalchemy_url(self) -> str:
        """Sync SQLAlchemy URL (postgresql://), percent-encoded."""
        return self._url("postgresql")

    @property
    def async_sqlalchemy_url(self) -> str:
        """Async SQLAlchemy URL (postgresql+asyncpg://), percent-encoded."""
        return self._url("postgresql+asyncpg")

    def params(self) -> dict[str, Any]:
        """Same keys as pgDriver.params(): host, port, username, password, database."""
        return {
            "host": self.host,
            "port": self.port,
            "username": self.user,
            "password": self.password,
            "database": self.database,
        }


def postgres_url(scheme: str, user: str, password: str, host: str, port: int | str, database: str) -> str:
    """Build a PostgreSQL URL: credentials and database percent-encoded, IPv6 hosts bracketed."""
    user, password = quote(user, safe=""), quote(password, safe="")
    host = f"[{host}]" if ":" in str(host) and not str(host).startswith("[") else host
    return f"{scheme}://{user}:{password}@{host}:{port}/{quote(str(database), safe='')}"


def build_credentials(role: DBRole, user: str | None, password: str | None) -> RoleCredentials | None:
    """Return the credentials, or None when both values are empty.

    Raises:
        RuntimeError: Only one of user and password is set.
    """
    if not user and not password:
        return None
    if not user or not password:
        prefix = _PREFIXES[role]
        raise RuntimeError(f"Incomplete PostgreSQL settings: set both {prefix}_USER and {prefix}_PWD, or neither.")
    if role in _READ_ONLY:
        host, port, database = conf.PG_HOST, conf.PG_PORT, conf.PG_DATABASE
    else:
        host, port, database = conf.DBHOST, conf.DBPORT, conf.DBNAME
    return RoleCredentials(role=role, user=user, password=password, host=host, port=port, database=database)


# Built at import: an incomplete configuration stops startup.
_CREDENTIALS: dict[DBRole, RoleCredentials | None] = {
    role: build_credentials(role, getattr(conf, f"{prefix}_USER"), getattr(conf, f"{prefix}_PWD"))
    for role, prefix in _PREFIXES.items()
}


def role_credentials(role: DBRole) -> RoleCredentials | None:
    """Return the configured credentials of a role, or None when it uses its fallback."""
    return _CREDENTIALS[role]


def role_user(role: DBRole) -> str | None:
    """Return the user a role connects with: its own, or the one of its default fallback."""
    if (credentials := role_credentials(role)) is not None:
        return credentials.user
    return conf.PG_USER if role in _READ_ONLY else conf.DBUSER


def role_dsn(role: DBRole, *, fallback: str | None = None) -> str:
    """Return the role DSN; when unset, `fallback` or the role's default DSN, unmodified."""
    if (credentials := role_credentials(role)) is not None:
        return credentials.dsn
    if fallback is not None:
        return fallback
    return conf.asyncpg_url if role in _READ_ONLY else conf.default_dsn
