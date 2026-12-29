"""Connection tests for resolved PostgreSQL credential overrides."""
import logging
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import unquote, urlsplit

import pytest

from querysource import db_roles
from querysource.auth.credentials import CredentialResolver, ResolvedCredentials
from querysource.datasources.drivers.pg import pgDriver
from querysource.db_roles import DBRole, build_credentials
from querysource.interfaces.connections import DATASOURCES, Connection


def _driver() -> pgDriver:
    """Build a named PostgreSQL datasource for connection tests."""
    return pgDriver(
        dsn="postgres://shared:shared@shared-host:5432/shared-db",
        host="shared-host",
        port=5432,
        database="shared-db",
        user="shared",
        password="shared",
    )


def _resolved(host="shared-host", port=5432, database="shared-db") -> ResolvedCredentials:
    """Build credentials for an override test."""
    return ResolvedCredentials(
        host=host,
        port=port,
        user="override-user",
        password="p@:/?#%w",
        database=database,
        source="user-override",
    )


@pytest.mark.asyncio
async def test_override_builds_encoded_dsn(monkeypatch) -> None:
    """The override password round-trips through the AsyncDB DSN."""
    driver = _driver()
    monkeypatch.setitem(DATASOURCES, "credential-test", driver)
    resolver = MagicMock()
    resolver.resolve.return_value = _resolved()

    with patch("querysource.interfaces.connections.AsyncDB", return_value=MagicMock()) as async_db:
        await Connection().datasource(
            "credential-test",
            {"username": "alice"},
            {"credential_resolver": resolver},
        )

    dsn = async_db.call_args.kwargs["dsn"]
    assert unquote(urlsplit(dsn).password) == "p@:/?#%w"
    assert urlsplit(dsn).hostname == "shared-host"
    assert async_db.call_args.kwargs["params"]["username"] == "override-user"
    resolver.resolve.assert_called_once()


@pytest.mark.asyncio
async def test_default_tier_is_not_an_override(monkeypatch) -> None:
    """PG defaults do not move a named datasource to the default server."""
    for key in (
        "PG_ALICE_HOST",
        "PG_ALICE_PORT",
        "PG_ALICE_USER",
        "PG_ALICE_PASSWORD",
        "PG_ALICE_DATABASE",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in {
        "PG_HOST": "default-host",
        "PG_PORT": "5433",
        "PG_USER": "default-user",
        "PG_PASSWORD": "default-password",
        "PG_DATABASE": "default-db",
    }.items():
        monkeypatch.setenv(key, value)
    driver = _driver()
    connection = Connection.__new__(Connection)
    connection.logger = MagicMock()

    monkeypatch.setitem(DATASOURCES, "default-tier-test", driver)
    with patch("querysource.interfaces.connections.AsyncDB", return_value=MagicMock()) as async_db:
        await connection.datasource(
            "default-tier-test",
            {"username": "alice"},
            {"credential_resolver": CredentialResolver()},
        )

    assert async_db.call_args.kwargs["dsn"] == driver.dsn
    assert async_db.call_args.kwargs["params"] == driver.params()


@pytest.mark.asyncio
async def test_named_datasource_never_changes_destination(monkeypatch, caplog) -> None:
    """An override on another host, port or database is ignored without secrets in logs."""
    driver = _driver()
    resolver = MagicMock()
    resolver.resolve.return_value = _resolved(
        host="other-host", port=6432, database="other-db"
    )
    connection = Connection.__new__(Connection)
    connection.logger = logging.getLogger("test-credential-override")
    monkeypatch.setitem(DATASOURCES, "destination-test", driver)

    with caplog.at_level(logging.WARNING):
        with patch("querysource.interfaces.connections.AsyncDB", return_value=MagicMock()) as async_db:
            await connection.datasource(
                "destination-test",
                {"username": "alice"},
                {"credential_resolver": resolver},
            )

    assert async_db.call_args.kwargs["dsn"] == driver.dsn
    assert async_db.call_args.kwargs["params"] == driver.params()
    assert "p@:/?#%w" not in caplog.text


def test_nested_session_userinfo_profile_is_forwarded() -> None:
    """The nested navigator-auth profile claim reaches the resolver."""
    from querysource.auth.user_filter import AUTH_SESSION_OBJECT

    driver = _driver()
    resolver = MagicMock()
    resolver.resolve.return_value = None

    driver.override_for(
        {AUTH_SESSION_OBJECT: {"credential_profile": "analytics-readonly"}},
        {"credential_resolver": resolver},
    )

    assert resolver.resolve.call_args.kwargs["credential_profile"] == "analytics-readonly"


@pytest.mark.asyncio
async def test_override_wins_over_role_credentials(monkeypatch) -> None:
    """A per-user override is selected before the configured multi-read role."""
    import querysource.interfaces.connections as connections
    from querysource import db_roles

    driver = _driver()
    driver.driver = "pg"
    resolver = MagicMock()
    resolver.resolve.return_value = _resolved()
    monkeypatch.setitem(
        connections.DRIVERS_CACHE,
        "querysource.datasources.drivers.pg",
        driver,
    )
    monkeypatch.setattr(Connection, "db_role", DBRole.MULTI_READ)
    monkeypatch.setitem(
        db_roles._CREDENTIALS,
        DBRole.MULTI_READ,
        build_credentials(DBRole.MULTI_READ, "role-user", "role-password"),
    )
    connection = Connection.__new__(Connection)
    connection.logger = MagicMock()

    with patch.object(connections, "AsyncDB", return_value=MagicMock()) as async_db:
        await connection.default_driver(
            "pg",
            session={"username": "alice"},
            app={"credential_resolver": resolver},
        )

    assert async_db.call_args.kwargs["dsn"].startswith("postgres://override-user:")
    assert "role-user" not in async_db.call_args.kwargs["dsn"]


@pytest.mark.asyncio
async def test_get_datasource_binds_the_name(monkeypatch) -> None:
    """get_datasource passes an untrusted name as a bound query argument."""
    name = "x' OR 1=1 --"
    DATASOURCES.pop(name, None)
    connection = Connection()
    db_connection = MagicMock()
    db_connection.queryrow = AsyncMock(return_value=(None, "missing"))
    db = MagicMock(connection=AsyncMock(return_value=db_connection))
    db_connection.__aenter__ = AsyncMock(return_value=db_connection)
    db_connection.__aexit__ = AsyncMock(return_value=False)
    connection.get_connection = MagicMock(return_value=db)

    assert await connection.get_datasource(name) is False

    sql, argument = db_connection.queryrow.await_args.args
    assert sql == "SELECT * FROM public.datasources WHERE name = $1"
    assert argument == name
    assert name not in sql


@pytest.mark.asyncio
async def test_override_keeps_dsn_options(monkeypatch) -> None:
    """Only the credentials change: TLS and other DSN options survive an override."""
    driver = _driver()
    driver.dsn = "postgres://shared:shared@shared-host:5432/shared-db?sslmode=require"
    monkeypatch.setitem(DATASOURCES, "options-test", driver)
    resolver = MagicMock()
    resolver.resolve.return_value = _resolved()

    with patch("querysource.interfaces.connections.AsyncDB", return_value=MagicMock()) as async_db:
        await Connection().datasource("options-test", {"username": "alice"}, {"credential_resolver": resolver})

    parts = urlsplit(async_db.call_args.kwargs["dsn"])
    assert parts.username == "override-user"
    assert unquote(parts.password) == "p@:/?#%w"
    assert parts.query == "sslmode=require"


@pytest.mark.asyncio
async def test_scope_is_recorded_once_with_one_warning(monkeypatch) -> None:
    """The scope comes from building the connection: no second resolution or warning."""
    monkeypatch.setitem(DATASOURCES, "scope-test", _driver())
    resolver = MagicMock()
    resolver.resolve.return_value = _resolved(host="other-host")
    connection = Connection.__new__(Connection)
    connection.logger = MagicMock()

    with patch("querysource.interfaces.connections.AsyncDB", return_value=MagicMock()):
        await connection.datasource("scope-test", {"username": "alice"}, {"credential_resolver": resolver})
        assert connection.last_credential_scope() is None
        resolver.resolve.return_value = _resolved()
        await connection.datasource("scope-test", {"username": "alice"}, {"credential_resolver": resolver})

    assert connection.last_credential_scope()
    assert connection.logger.warning.call_count == 1
    assert resolver.resolve.call_count == 2


def test_postgres_url_encodes_database_and_brackets_ipv6() -> None:
    """The shared URL builder survives IPv6 hosts and reserved characters."""
    parts = urlsplit(db_roles.postgres_url("postgres", "u", "p@", "::1", 5432, "my db/x"))

    assert parts.hostname == "::1"
    assert unquote(parts.password) == "p@"
    assert unquote(parts.path.lstrip("/")) == "my db/x"
