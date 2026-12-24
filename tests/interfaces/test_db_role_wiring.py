"""PostgreSQL user of each QuerySource function (FEAT-187)."""

import importlib
import logging as _stdlib_logging
import sys
import types
from unittest.mock import AsyncMock, MagicMock

import pytest

# navconfig's optional logstash probe opens a socket during import. Keep these
# unit tests runnable in offline sandboxes, matching the repository's existing
# test convention for this dependency.
try:
    import navconfig.logging  # noqa: F401
except Exception:
    _fake = types.ModuleType("navconfig.logging")
    _fake.logging = _stdlib_logging
    _fake.loglevel = _stdlib_logging.INFO
    sys.modules["navconfig.logging"] = _fake

from querysource import db_roles
from querysource.db_roles import DBRole
from querysource.exceptions import ConfigError


def configure(monkeypatch, role: DBRole, user: str = "role_user") -> db_roles.RoleCredentials:
    """Give a role its own user for one test."""
    credentials = db_roles.build_credentials(role, user, "p@ss/word")
    monkeypatch.setitem(db_roles._CREDENTIALS, role, credentials)
    return credentials


@pytest.fixture(autouse=True)
def unset_roles(monkeypatch):
    """Start with every role unset, whatever the developer's environment has."""
    for role in DBRole:
        monkeypatch.setitem(db_roles._CREDENTIALS, role, None)


def fresh_query_connection(monkeypatch):
    """Reload QueryConnection so its singleton cache is isolated per test."""
    from querysource import connections

    module = importlib.reload(connections)
    monkeypatch.setattr(module, "DATASOURCES", {})
    return module, module.QueryConnection()


def fake_db(**results) -> tuple[MagicMock, MagicMock]:
    """Return (db, conn): ``await db.connection()`` gives an async context manager."""
    conn = MagicMock(**{name: AsyncMock(return_value=value) for name, value in results.items()})
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(connection=AsyncMock(return_value=conn)), conn


@pytest.mark.asyncio
async def test_pool_uses_management(monkeypatch):
    """The master pool uses management credentials while lazy mode remains PG-based."""
    module, qconn = fresh_query_connection(monkeypatch)
    pool = MagicMock(connect=AsyncMock())
    monkeypatch.setattr(module, "AsyncPool", MagicMock(return_value=pool))
    qconn._fetch_datasources = AsyncMock(return_value=[])

    await qconn.start()

    assert module.AsyncPool.call_args.kwargs["dsn"] == db_roles.conf.default_dsn

    configured = configure(monkeypatch, DBRole.MANAGEMENT)
    module, qconn = fresh_query_connection(monkeypatch)
    pool = MagicMock(connect=AsyncMock())
    monkeypatch.setattr(module, "AsyncPool", MagicMock(return_value=pool))
    qconn._fetch_datasources = AsyncMock(return_value=[])
    await qconn.start()
    assert module.AsyncPool.call_args.kwargs["dsn"] == configured.dsn

    lazy_db = MagicMock(connection=AsyncMock())
    monkeypatch.setattr(module, "AsyncDB", MagicMock(return_value=lazy_db))
    lazy = module.QueryConnection(lazy=True)
    await lazy.start()
    assert module.AsyncDB.call_args.kwargs["dsn"] == db_roles.conf.asyncpg_url


@pytest.mark.asyncio
async def test_datasource_load_connection(monkeypatch):
    """Datasource loading reuses the pool for equal DSNs and closes direct connections."""
    module, qconn = fresh_query_connection(monkeypatch)
    pool_conn = MagicMock()
    pool_conn.__aenter__ = AsyncMock(return_value=pool_conn)
    pool_conn.__aexit__ = AsyncMock(return_value=False)
    pool_conn.query = AsyncMock(return_value=([], None))
    qconn._postgres = MagicMock(acquire=AsyncMock(return_value=pool_conn))

    assert await qconn._fetch_datasources() == []
    qconn._postgres.acquire.assert_awaited_once()

    configure(monkeypatch, DBRole.DATASOURCES)
    direct_db, direct_conn = fake_db(query=([], None))
    qconn.get_connection = MagicMock(return_value=direct_db)
    assert await qconn._fetch_datasources() == []
    qconn.get_connection.assert_called_once_with(
        driver="pg", evt=qconn._loop, dsn=db_roles.role_dsn(DBRole.DATASOURCES)
    )
    direct_conn.__aexit__.assert_awaited_once()

    direct_conn.query = AsyncMock(return_value=([], "database unavailable"))
    with pytest.raises(ConfigError):
        await qconn._fetch_datasources()
    assert direct_conn.__aexit__.await_count == 2


@pytest.mark.asyncio
async def test_get_datasource_role_and_binding(monkeypatch):
    """Cache misses use the datasource role and pass untrusted names as parameters."""
    from querysource.interfaces import connections

    instance = connections.Connection()
    db, conn = fake_db(queryrow=(None, "missing"))
    instance.get_connection = MagicMock(return_value=db)
    name = "x' OR 1=1 --"

    assert await instance.get_datasource(name) is False
    instance.get_connection.assert_called_once_with(
        driver="pg", dsn=db_roles.conf.asyncpg_url
    )
    sql, argument = conn.queryrow.await_args.args
    assert sql == "SELECT * FROM public.datasources WHERE name = $1"
    assert argument == name
    assert name not in sql

    configured = configure(monkeypatch, DBRole.DATASOURCES)
    instance.get_connection.reset_mock()
    assert await instance.get_datasource(name) is False
    assert instance.get_connection.call_args.kwargs["dsn"] == configured.dsn


def test_datasource_view_role(monkeypatch):
    """Datasource management API connections use the datasource role."""
    from querysource.datasources.handlers import datasource

    configured = configure(monkeypatch, DBRole.DATASOURCES)
    async_db = MagicMock()
    async_db_cls = MagicMock(return_value=async_db)
    monkeypatch.setattr(datasource, "AsyncDB", async_db_cls)

    connection = datasource.DatasourceView.__new__(datasource.DatasourceView).get_connection()

    assert connection is async_db
    async_db_cls.assert_called_once_with("pg", dsn=configured.dsn)


def test_startup_log_has_no_secret(monkeypatch):
    """Startup logs identify users and configuration state without credentials or DSNs."""
    module, qconn = fresh_query_connection(monkeypatch)
    secret = "p@ss/word"
    configure(monkeypatch, DBRole.DATASOURCES, user="datasource_user")
    qconn.logger.info = MagicMock()

    qconn._log_db_roles()

    assert qconn.logger.info.call_count == len(DBRole)
    logged = repr(qconn.logger.info.call_args_list)
    assert secret not in logged
    assert "p%40ss%2Fword" not in logged
    assert all(role.value in logged for role in DBRole)
