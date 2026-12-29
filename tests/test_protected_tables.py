"""Unit tests for querysource.interfaces.protected_tables (FEAT-185, TASK-963)."""
import importlib
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web

from querysource.interfaces.protected_tables import (
    ProtectedTableError,
    ensure_sql_writable,
    ensure_table_writable,
)

REJECTED = [
    "INSERT INTO public.datasources(name) VALUES (1)",
    'UPDATE "public"."datasources" SET a=1',
    "DELETE FROM Public.DataSources",
    "WITH x AS (DELETE FROM datasources RETURNING *) SELECT * FROM x",
    "SELECT 1 INTO datasources",
    "TRUNCATE datasources",
    "ALTER TABLE datasources ADD x int",
    "CREATE VIEW v AS SELECT * FROM datasources",
    "insert/**/into/**/public./**/datasources values(1)",
    'INSERT INTO U&"d\\0061tasources" VALUES (1)',
]
ALLOWED = [
    "SELECT * FROM public.datasources",
    "SELECT updated_at, created_at FROM datasources",
    "INSERT INTO my_datasources VALUES (1)",
    "UPDATE troc.stores SET a = 1",
    {"collection": "datasources", "insert": 1},
    None,
]


def _rejections(caplog: pytest.LogCaptureFixture) -> list:
    """Return the messages of the rejection records."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Protected table write rejected")
    ]


@pytest.mark.parametrize("sql", REJECTED)
def test_sql_rejects_writes(sql, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(ProtectedTableError) as exc:
        ensure_sql_writable(sql, source="t")
    assert exc.value.code == 403
    messages = _rejections(caplog)
    assert len(messages) == 1
    assert sql not in messages[0]
    assert sql not in str(exc.value)


@pytest.mark.parametrize("sql", ALLOWED)
def test_sql_allows(sql):
    ensure_sql_writable(sql, source="t")


@pytest.mark.parametrize(
    "schema,table",
    [
        (None, "datasources"),
        ("", "DataSources"),
        ('"public"', '"datasources"'),
        ("navigator", "public.datasources"),
        ("navigator.public", "datasources"),
        ("public", "x; drop"),
        ("public", 'a"b'),
    ],
)
def test_table_rejects(schema, table, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(ProtectedTableError) as exc:
        ensure_table_writable(schema, table, source="t")
    assert exc.value.code == 403
    assert len(_rejections(caplog)) == 1


@pytest.mark.parametrize("schema,table", [("troc", "datasources"), ("public", "stores")])
def test_table_allows(schema, table):
    ensure_table_writable(schema, table, source="t")


SQL = "INSERT INTO public.datasources(name) VALUES ('x')"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "querysource.providers.sql:sqlProvider",
        "querysource.providers.db:dbProvider",
        "querysource.providers.default:defaultProvider",
    ],
)
async def test_query_paths_reject_providers(path):
    """Provider query paths reject a protected-table write before connecting."""
    module_name, class_name = path.split(":")
    provider_class = getattr(importlib.import_module(module_name), class_name)
    provider = provider_class.__new__(provider_class)
    provider._query = SQL
    provider._connection = MagicMock()
    provider._logger = MagicMock()

    with pytest.raises(ProtectedTableError) as exc:
        await provider.query()

    assert exc.value.code == 403
    provider._connection.connection.assert_not_called()


@pytest.mark.asyncio
async def test_query_paths_reject_executor():
    """Executor rejects a protected-table write before resolving a connection."""
    from querysource.queries.executor import Executor

    executor = Executor.__new__(Executor)
    executor._query = MagicMock(query=SQL)

    with pytest.raises(ProtectedTableError) as exc:
        await executor.query()

    assert exc.value.code == 403
    executor._query.datasource.assert_not_called()
    executor._query.driver.assert_not_called()


@pytest.mark.asyncio
async def test_query_paths_reject_query_object():
    """Raw QueryObject execution rejects a protected-table write before connecting."""
    from querysource.queries.obj import QueryObject

    query = QueryObject.__new__(QueryObject)
    query._type = "query"
    query._qs = MagicMock()
    query._qs.query = SQL
    query.output_format = MagicMock()

    with pytest.raises(ProtectedTableError) as exc:
        await query.query()

    assert exc.value.code == 403
    query._qs.connection.connection.assert_not_called()


@pytest.mark.asyncio
async def test_test_slug_rejects():
    """Testing a slug rejects a protected write without running EXPLAIN ANALYZE."""
    from querysource.handlers.service import QueryService

    service = QueryService.__new__(QueryService)
    service.logger = MagicMock()
    service.query_parameters = MagicMock(return_value={})
    service.match_parameters = MagicMock(return_value={"slug": "protected"})
    service.json_data = AsyncMock(return_value={})
    service.format = MagicMock(return_value="json")
    service.Error = lambda **kwargs: web.HTTPForbidden(text=kwargs["message"])
    query = MagicMock()
    query.build_provider = AsyncMock()
    query.dry_run = AsyncMock(return_value=(SQL, None))
    query.close = AsyncMock()
    service._enforce_source_use = AsyncMock()
    service.get_source = AsyncMock(return_value=query)
    request = MagicMock(spec=web.Request)
    request.get = MagicMock(return_value=None)

    with pytest.raises(web.HTTPForbidden) as exc:
        await service.test_slug(request)

    assert exc.value.status == 403
    query.provider.connection.assert_not_called()
    query.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_query_path_allows_protected_table_read():
    """A read of the protected table still reaches the provider connection."""
    from querysource.providers.sql import sqlProvider

    provider = sqlProvider.__new__(sqlProvider)
    provider._query = "SELECT * FROM public.datasources"
    provider._logger = MagicMock()
    provider._result = None
    connection = MagicMock()
    connection.query = AsyncMock(return_value=([{"name": "x"}], None))
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=connection)
    context.__aexit__ = AsyncMock(return_value=False)
    provider._connection = MagicMock()
    provider._connection.connection = AsyncMock(return_value=context)

    result, error = await provider.query()

    assert result == [{"name": "x"}]
    assert error is None
    provider._connection.connection.assert_awaited_once()


@pytest.mark.parametrize(
    "table",
    ["datasources CASCADE", "x, public.datasources", "datasources*", "datasources ADD COLUMN x text, ADD"],
)
def test_table_name_with_extra_sql_is_rejected(table):
    with pytest.raises(ProtectedTableError):
        ensure_table_writable("public", table, source="Table")
