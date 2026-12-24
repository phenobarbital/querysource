"""PostgreSQL user of each QuerySource function (FEAT-187)."""

import importlib
from unittest.mock import AsyncMock, MagicMock

import pytest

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


def fresh_query_connection(monkeypatch, **kwargs):
    """Reload QueryConnection so its singleton cache is isolated per test."""
    from querysource import connections

    module = importlib.reload(connections)
    monkeypatch.setattr(module, "DATASOURCES", {})
    return module, module.QueryConnection(**kwargs)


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

    module, lazy = fresh_query_connection(monkeypatch, lazy=True)
    lazy_db = MagicMock(connection=AsyncMock())
    monkeypatch.setattr(module, "AsyncDB", MagicMock(return_value=lazy_db))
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


@pytest.mark.asyncio
async def test_executor_role(monkeypatch):
    """Executor operations use the configured executor DSN and retain the fallback otherwise."""
    from types import SimpleNamespace

    from querysource.queries.executor import Executor

    module = importlib.import_module("querysource.interfaces.connections")
    executor_module = importlib.import_module("querysource.queries.executor")
    conn = MagicMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    conn.is_connected.return_value = True
    db = MagicMock(connection=AsyncMock(return_value=conn), query=AsyncMock(return_value=([], None)))
    monkeypatch.setattr(module, "AsyncDB", MagicMock(return_value=db))

    configured = configure(monkeypatch, DBRole.EXECUTOR)
    introspector = SimpleNamespace(supported=True, tables=AsyncMock(return_value=[]), columns=AsyncMock(return_value=[]))
    monkeypatch.setattr(executor_module, "get_introspector", MagicMock(return_value=introspector))
    for operation in ("query", "dry_run", "introspect"):
        executor = Executor()
        executor.start({"query": "SELECT 1", "driver": "pg"})
        await getattr(executor, operation)()
        assert module.AsyncDB.call_args.kwargs["dsn"] == configured.dsn

    monkeypatch.setitem(db_roles._CREDENTIALS, DBRole.EXECUTOR, None)
    executor = Executor()
    executor.start({"query": "SELECT 1", "driver": "pg"})
    await executor.default_driver("pg")
    assert module.AsyncDB.call_args.kwargs["dsn"] == db_roles.conf.asyncpg_url


@pytest.mark.asyncio
async def test_multi_read_role_and_semantic_connection(monkeypatch):
    """MultiQuery reads and semantic providers share the configured read connection."""
    from types import SimpleNamespace

    from querysource.providers.semantic import semanticProvider
    from querysource.queries.obj import QueryObject

    module = importlib.import_module("querysource.interfaces.connections")
    db, _ = fake_db()
    monkeypatch.setattr(module, "AsyncDB", MagicMock(return_value=db))
    configured = configure(monkeypatch, DBRole.MULTI_READ)

    query = QueryObject("multi", {"query": "SELECT 1"})
    await query.default_driver("pg")
    assert module.AsyncDB.call_args.kwargs["dsn"] == configured.dsn

    db_connection, provider = await query.get_provider(SimpleNamespace(provider="db"))
    assert provider is not None
    assert db_connection is not None
    assert module.AsyncDB.call_args.kwargs["dsn"] == configured.dsn

    semantic_connection, provider = await query.get_provider(SimpleNamespace(provider="semantic"))
    assert provider is not None
    assert semantic_connection is not None
    assert module.AsyncDB.call_args.kwargs["dsn"] == configured.dsn

    semantic = semanticProvider.__new__(semanticProvider)
    semantic._loop = query._loop
    semantic.resource = SimpleNamespace(connection=None)
    semantic._connection = semantic_connection
    semantic._datasource_name = None
    semantic._driver = None
    await semantic._resolve_datasource()
    assert semantic._connection is semantic_connection


@pytest.mark.asyncio
async def test_role_scope(monkeypatch):
    """Admin, named datasource, explicit DSN, and QS semantic connections keep their scope."""
    from types import SimpleNamespace

    from querysource.interfaces.connections import DATASOURCES, Connection
    from querysource.queries.qs import QS

    configure(monkeypatch, DBRole.EXECUTOR)
    configured = configure(monkeypatch, DBRole.MULTI_READ)
    connection = Connection()
    assert connection.db_role is None
    assert connection.default_dsn == db_roles.conf.asyncpg_url
    assert Connection(dsn="postgres://x").default_dsn == "postgres://x"

    admin_module = importlib.import_module("querysource.interfaces.connections")
    admin_db, _ = fake_db()
    monkeypatch.setattr(admin_module, "AsyncDB", MagicMock(return_value=admin_db))
    await connection.default_driver("pg_admin")
    assert admin_module.AsyncDB.call_args.kwargs["dsn"] != configured.dsn

    datasource = SimpleNamespace(driver_type="asyncdb", driver="pg", dsn="postgres://named", params=dict)
    monkeypatch.setitem(DATASOURCES, "named", datasource)
    named_connection, _ = await connection.datasource("named")
    assert named_connection is datasource
    assert admin_module.AsyncDB.call_args.kwargs["dsn"] == "postgres://named"

    qs = QS("some_slug")
    semantic_connection, _ = await qs.get_provider(SimpleNamespace(provider="semantic"))
    assert qs.db_role is None
    assert semantic_connection is None
