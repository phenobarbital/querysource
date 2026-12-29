"""Tests for BigQuery typed column discovery."""

from types import SimpleNamespace

import pytest
from google.api_core.exceptions import BadRequest, NotFound

from querysource.exceptions import ParserError
from querysource.providers.bigquery import bigqueryProvider


class _Client:
    def __init__(self, schema):
        self.schema = schema
        self.calls = []

    def query(self, sentence, *, job_config):
        self.calls.append((sentence, job_config))
        return SimpleNamespace(schema=self.schema)


class _Conn:
    def __init__(self, schema):
        self._connection = _Client(schema)
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def get_query_config(self, **kwargs):
        self.calls.append(("get_query_config", kwargs))
        return kwargs


class _ProviderConnection:
    def __init__(self, conn):
        self.conn = conn

    async def connection(self):
        return self.conn


@pytest.mark.asyncio
async def test_bigquery_describe_columns():
    """Describe a query through the BigQuery dry-run client call only."""
    conn = _Conn([SimpleNamespace(name="a", field_type="INT64")])
    provider = bigqueryProvider.__new__(bigqueryProvider)
    provider._query = "SELECT 1 AS a"
    provider._connection = _ProviderConnection(conn)

    result = await provider.describe_columns()

    assert result == [{"name": "a", "type": "INT64"}]
    assert conn.calls == [("get_query_config", {"dry_run": True, "use_query_cache": False})]
    assert len(conn._connection.calls) == 1


@pytest.mark.asyncio
async def test_bigquery_describe_columns_without_query_returns_empty():
    """Do not connect or call BigQuery when no query was rendered."""
    provider = bigqueryProvider.__new__(bigqueryProvider)
    provider._query = None
    provider._connection = None

    assert await provider.describe_columns() == []


@pytest.mark.asyncio
async def test_bigquery_describe_columns_raises_parser_error_for_invalid_schema():
    """Translate an invalid dry-run schema into the provider parser error."""
    conn = _Conn([SimpleNamespace(name="a")])
    provider = bigqueryProvider.__new__(bigqueryProvider)
    provider._query = "SELECT 1 AS a"
    provider._connection = _ProviderConnection(conn)

    with pytest.raises(ParserError, match="Invalid Query or Column"):
        await provider.describe_columns()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [BadRequest("syntax error"), NotFound("no such table")])
async def test_bigquery_describe_columns_raises_parser_error_for_rejected_statement(error):
    """A statement BigQuery rejects during the dry run raises the provider parser error."""

    class _RejectingClient:
        def query(self, sentence, *, job_config):
            raise error

    conn = _Conn([])
    conn._connection = _RejectingClient()
    provider = bigqueryProvider.__new__(bigqueryProvider)
    provider._query = "SELECT nope"
    provider._connection = _ProviderConnection(conn)

    with pytest.raises(ParserError, match="Invalid Query or Column"):
        await provider.describe_columns()


@pytest.mark.parametrize(
    ("field_type", "mode", "expected"),
    [("INTEGER", "NULLABLE", "INT64"), ("INTEGER", "REPEATED", "STRING"), ("FLOAT", "NULLABLE", "FLOAT")],
)
def test_bigquery_column_type(field_type, mode, expected):
    field = SimpleNamespace(name="a", field_type=field_type, mode=mode)
    assert bigqueryProvider._column_type(field) == expected
