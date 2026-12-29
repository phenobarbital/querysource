"""Scheduler run details captured by MultiQuery destinations."""

from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest

import querysource.queries.multi.destinations.execute_sql as execute_sql
from querysource.queries.multi.destinations.execute_sql import ExecuteSQLDestination
from querysource.queries.multi.destinations.table import TableDestination
from querysource.scheduler.history import run_details


@pytest.mark.parametrize("tracked", [True, False])
async def test_execute_sql_details(
    monkeypatch: pytest.MonkeyPatch, tracked: bool
) -> None:
    """Capture a snapshot of status tags while preserving data pass-through."""
    data = pd.DataFrame({"id": [1]})
    statements = ["DELETE FROM reporting.summary", "INSERT INTO reporting.summary VALUES (1)"]
    status_tags = ["DELETE 2", "INSERT 0 1"]
    monkeypatch.setattr(execute_sql, "guard_statements", MagicMock(return_value=statements))
    execute = AsyncMock(return_value=status_tags)
    monkeypatch.setattr(execute_sql, "execute_guarded", execute)
    destination = ExecuteSQLDestination(data, sql=statements)

    token = run_details.set({} if tracked else None)
    try:
        assert await destination.run() is data
        execute.assert_awaited_once()
        assert destination.results == status_tags
        status_tags.append("DELETE 0")
        expected = {"execute_sql": [["DELETE 2", "INSERT 0 1"]]} if tracked else None
        assert run_details.get() == expected
    finally:
        run_details.reset(token)


@pytest.mark.parametrize("tracked", [True, False])
@pytest.mark.parametrize("driver", ["pg", "bigquery"])
async def test_table_details(
    monkeypatch: pytest.MonkeyPatch, tracked: bool, driver: str
) -> None:
    """Capture one entry per frame on both Table write paths when tracked."""
    data = {
        "first": pd.DataFrame({"id": [1, 2]}),
        "second": pd.DataFrame({"id": [3]}),
    }
    destination = TableDestination(
        data, driver=driver, schema="reporting", table="summary", method="upsert"
    )
    engine = MagicMock(is_external=driver == "bigquery", close=AsyncMock())
    to_sql = MagicMock()
    monkeypatch.setattr(pd.DataFrame, "to_sql", to_sql)
    if engine.is_external:
        engine.db_upsert = AsyncMock()
    monkeypatch.setattr(destination, "_build_engine", MagicMock(return_value=engine))

    token = run_details.set({} if tracked else None)
    try:
        assert await destination.run() is data
        if engine.is_external:
            assert engine.db_upsert.await_count == 2
            to_sql.assert_not_called()
        else:
            assert to_sql.call_count == 2
        engine.close.assert_awaited_once()
        entries = [
            {"schema": "reporting", "table": "summary", "rows": rows, "method": "upsert"}
            for rows in (2, 1)
        ]
        assert run_details.get() == ({"table": entries} if tracked else None)
    finally:
        run_details.reset(token)
