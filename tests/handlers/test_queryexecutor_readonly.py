import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from querysource.handlers.executor import QueryExecutor
from querysource.queries.executor import Executor

URL = "/api/v1/queries/run"


class FakeConn:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def is_connected(self):
        return True

    def output_format(self, frmt):
        return None


@pytest.fixture
def fake_db():
    db = MagicMock()
    db.connection = AsyncMock(return_value=FakeConn())
    db.query = AsyncMock(return_value=([{"a": 1}], None))
    return db


@pytest_asyncio.fixture
async def client(monkeypatch, fake_db):
    source = SimpleNamespace(driver="sqlserver")
    monkeypatch.setattr(Executor, "default_driver", AsyncMock(return_value=("asyncdb", fake_db)))
    monkeypatch.setattr(Executor, "datasource", AsyncMock(return_value=(source, fake_db)))
    app = web.Application()
    app.router.add_post(URL, QueryExecutor().query)
    async with TestClient(TestServer(app)) as test_client:
        yield test_client


@pytest.mark.parametrize("query", ["DROP TABLE t", "ALTER TABLE t ADD c int"])
async def test_run_rejects_drop(client, fake_db, query):
    resp = await client.post(URL, json={"query": query, "driver": "pg"})
    assert resp.status == 403
    fake_db.connection.assert_not_called()


async def test_run_rejects_unparseable(client, fake_db):
    resp = await client.post(URL, json={"query": "SELECT (", "driver": "pg"})
    assert resp.status == 400
    fake_db.connection.assert_not_called()


async def test_run_select_keeps_sql_and_parameters_private(client, fake_db, caplog):
    payload = {"query": "SELECT 1", "driver": "pg", "parameters": {"b": "s3cret"}}
    with caplog.at_level(logging.DEBUG, logger="QS.Executor"):
        resp = await client.post(URL, json=payload)
    assert resp.status == 200
    fake_db.query.assert_awaited_once_with("SELECT 1", b="s3cret")
    assert "SELECT 1" not in caplog.text
    assert "s3cret" not in caplog.text


async def test_rejection_logs_warning_without_query(client, fake_db, caplog):
    query = "DROP TABLE secret_table"
    with caplog.at_level(logging.DEBUG, logger="QS.Executor"):
        resp = await client.post(URL, json={"query": query, "driver": "pg"})
    assert resp.status == 403
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert query not in warnings[0].getMessage()
    assert not any("queries/run driver=" in record.getMessage() for record in caplog.records)


async def test_datasource_driver_selects_dialect(client, fake_db):
    resp = await client.post(URL, json={"query": "SELECT TOP 5 * FROM [a].[b]", "datasource": "warehouse"})
    assert resp.status == 200
    fake_db.query.assert_awaited_once_with("SELECT TOP 5 * FROM [a].[b]")


async def test_run_unsupported_driver_is_a_client_error(client, fake_db):
    resp = await client.post(URL, json={"query": "r.table('t')", "driver": "rethink"})
    assert resp.status == 400
    fake_db.connection.assert_not_called()


async def test_run_rejects_mongo_javascript_in_parameters(client, fake_db):
    payload = {"query": {"collection": "c"}, "driver": "mongo", "parameters": {"filter": {"$where": "1"}}}
    resp = await client.post(URL, json=payload)
    assert resp.status == 403
    fake_db.connection.assert_not_called()
