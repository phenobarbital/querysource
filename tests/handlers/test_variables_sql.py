"""SQL construction in VariablesService: request values are bound, stored SQL is checked (FEAT-185)."""
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from querysource.handlers.variables import VariablesService

PAYLOAD = "x'; INSERT INTO public.datasources(name) VALUES ('evil'); --"


@pytest.fixture
def service(monkeypatch):
    """Return (service, conn) with a fake database connection and Redis."""
    conn = MagicMock()
    conn.query = AsyncMock(return_value=([], None))
    conn.queryrow = AsyncMock(return_value=({"program_id": 1, "value": "2026-01-01"}, None))
    # An empty command tag keeps the handlers away from Redis.
    conn.execute = AsyncMock(return_value=("", None))
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    db = MagicMock(connection=AsyncMock(return_value=conn))
    svc = VariablesService.__new__(VariablesService)
    monkeypatch.setattr(svc, "get_db", lambda: db, raising=False)
    monkeypatch.setattr(svc, "get_redis", MagicMock(), raising=False)
    return svc, conn


def _fake_request(monkeypatch, svc, params, content):
    """Fake the request helpers that post() uses."""
    monkeypatch.setattr(svc, "get_arguments", lambda: params, raising=False)
    monkeypatch.setattr(svc, "json_data", AsyncMock(return_value=content), raising=False)
    monkeypatch.setattr(svc, "close", AsyncMock(), raising=False)
    monkeypatch.setattr(svc, "json_response", MagicMock(), raising=False)
    monkeypatch.setattr(svc, "error", MagicMock(), raising=False)
    monkeypatch.setattr(svc, "critical", MagicMock(), raising=False)


def _assert_bound_update(conn, args):
    sql, *bound = conn.execute.await_args.args
    assert "evil" not in sql
    assert "$1" in sql and "$3" in sql
    assert bound == args


async def test_variables_bound_lookup(service):
    svc, conn = service
    await svc.get_variables(PAYLOAD, "7", PAYLOAD)
    sql, *args = conn.query.await_args.args
    assert "evil" not in sql
    assert args == [PAYLOAD, "7", PAYLOAD.upper()]


async def test_variables_bound_program_id(service):
    svc, conn = service
    assert await svc.get_program_id(PAYLOAD) == 1
    sql, *args = conn.queryrow.await_args.args
    assert "evil" not in sql
    assert args == [PAYLOAD]


@pytest.mark.parametrize(
    "attributes, row_key",
    [({"table": "troc.stats", "column": "value"}, "value"), ({"sql": "SELECT now() AS value"}, "value")],
)
async def test_variables_bound_update(service, monkeypatch, attributes, row_key):
    svc, conn = service
    monkeypatch.setattr("querysource.handlers.variables.format_date", lambda value, fmt: PAYLOAD)
    await svc.update_variables([{"variable_name": PAYLOAD, "attributes": attributes, "program_id": 3}])
    _assert_bound_update(conn, [PAYLOAD, 3, PAYLOAD])


async def test_variables_bound_post_single(service, monkeypatch):
    svc, conn = service
    _fake_request(monkeypatch, svc, {"program": PAYLOAD, "variable": PAYLOAD}, {"value": PAYLOAD})
    await svc.post()
    _assert_bound_update(conn, [PAYLOAD, PAYLOAD, PAYLOAD])


async def test_variables_bound_post_many(service, monkeypatch):
    svc, conn = service
    _fake_request(monkeypatch, svc, {"program": PAYLOAD}, {PAYLOAD: 42})
    await svc.post()
    # Non-string values are stored as their text form.
    _assert_bound_update(conn, ["42", PAYLOAD, PAYLOAD])


@pytest.mark.parametrize(
    "attributes",
    [
        {"sql": "INSERT INTO public.datasources(name) VALUES ('evil')"},
        {"table": "x; DELETE FROM public.datasources", "column": "c"},
    ],
)
async def test_variables_stored_sql(service, caplog, attributes):
    svc, conn = service
    with caplog.at_level(logging.WARNING):
        data = await svc.update_variables([{"variable_name": "V", "attributes": attributes, "program_id": 3}])
    assert data == {}
    conn.queryrow.assert_not_awaited()
    conn.execute.assert_not_awaited()
    assert "Protected table write rejected" in caplog.text
