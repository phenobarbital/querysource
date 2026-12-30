"""DefinitionRepository.odata_enabled: one bound query for every published definition."""

from __future__ import annotations

import datetime
import logging
from typing import Any

import asyncpg
import pytest
from asyncdb.drivers.pg import UndefinedColumnError, UndefinedTableError
from asyncdb.exceptions import ProviderError, StatementError, UninitializedError

from querysource.repositories.definitions import DefinitionRepository
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity, QueryStore

STORE = QueryStore("db", "public", "queries", True, frozenset({"query_slug", "program_slug"}))


def _row(slug: str, **overrides: Any) -> dict:
    """Return one persisted legacy-store row."""
    return {
        "query_slug": slug,
        "program_slug": "sales",
        "attributes": {"odata": {"enabled": True}},
        "query_raw": "SELECT 1",
        "created_at": datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc),
        "updated_at": datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc),
        **overrides,
    }


class _Conn:
    """Record reads and answer them from fixed rows."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, tuple]] = []

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        self.calls.append((sql, args))
        return list(self.rows)

    async def fetch_one(self, sql: str, *args: Any) -> dict | None:
        return next((row for row in self.rows if row["query_slug"] == args[0]), None)

    async def __aenter__(self) -> _Conn:
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False


class _FailingConn(_Conn):
    """Connection whose fetch operation raises a configured driver error."""

    def __init__(self, error: Exception) -> None:
        super().__init__([])
        self.error = error

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        raise self.error

    async def fetch_one(self, sql: str, *args: Any) -> dict | None:
        raise self.error


def _repository(conn: _Conn) -> DefinitionRepository:
    """Return a repository over the stub connection."""

    async def connection_factory() -> _Conn:
        return conn

    return DefinitionRepository(registry=None, connection_factory=connection_factory)


def _wrapped_error(error_type: type[Exception], cause: BaseException) -> Exception:
    """Build the asyncdb wrapper shape with the underlying driver cause."""
    error = error_type("driver password=secret")
    error.__cause__ = cause
    return error


async def _read(repository: DefinitionRepository, method: str) -> Any:
    """Run one of the two reads under test."""
    if method == "get":
        return await repository.get(QueryIdentity(STORE, "a"))
    if method == "program_rows":
        return await repository.program_rows(STORE, ["a"], 'lower("program_slug") = ANY($2::text[])', (["sales"],))
    return await repository.odata_enabled(STORE)


@pytest.mark.asyncio
async def test_one_query_with_bound_flag() -> None:
    """Every row comes from a single qualified query with the flag bound."""
    conn = _Conn([_row("a"), _row("b")])
    loaded = await _repository(conn).odata_enabled(STORE)

    assert [item.identity.slug for item in loaded] == ["a", "b"]
    [(sql, args)] = conn.calls
    assert args == (True,)
    assert 'FROM "public"."queries"' in sql
    assert "to_jsonb($1::boolean)" in sql and 'ORDER BY "query_slug"' in sql


@pytest.mark.asyncio
async def test_invalid_row_is_logged_and_omitted(caplog: pytest.LogCaptureFixture) -> None:
    """A row that does not validate does not hide the others."""
    conn = _Conn([_row("broken", cache_timeout="not-a-number"), _row("good")])
    with caplog.at_level(logging.WARNING):
        loaded = await _repository(conn).odata_enabled(STORE)

    assert [item.identity.slug for item in loaded] == ["good"]
    assert "Omitting invalid stored definition for slug 'broken'" in caplog.text


@pytest.mark.asyncio
async def test_revision_matches_get_for_the_same_row() -> None:
    """Continuation tokens keep their meaning between the two reads."""
    repository = _repository(_Conn([_row("a")]))
    [listed] = await repository.odata_enabled(STORE)
    single = await repository.get(QueryIdentity(STORE, "a"))

    assert listed.revision == single.revision
    assert listed.runtime.program_slug == single.runtime.program_slug == "sales"


@pytest.mark.parametrize("method", ["odata_enabled", "get", "program_rows"])
@pytest.mark.parametrize(
    "error_factory, acquire",
    [
        (lambda: UninitializedError("database password=secret"), True),
        (lambda: asyncpg.InterfaceError("pool is closed"), True),
        (lambda: asyncpg.InterfaceError("pool is closing"), True),
        (lambda: _wrapped_error(ProviderError, asyncpg.InterfaceError("connection is closed")), False),
        (
            lambda: _wrapped_error(Exception, ConnectionResetError("connection reset password=secret")),
            False,
        ),
        (
            lambda: _wrapped_error(
                ProviderError,
                asyncpg.exceptions.ConnectionDoesNotExistError("connection lost password=secret"),
            ),
            False,
        ),
        (
            lambda: _wrapped_error(StatementError, UndefinedTableError('relation "secret" does not exist')),
            False,
        ),
    ],
    ids=[
        "acquire-uninitialized",
        "closed-pool",
        "closing-pool",
        "closed-connection",
        "fetch-reset",
        "fetch-provider-lost",
        "fetch-missing-table",
    ],
)
async def test_store_outages_are_translated(method: str, error_factory: Any, acquire: bool) -> None:
    """All definition reads expose a generic 503 for store outages."""
    error = error_factory()
    if acquire:

        async def connection_factory() -> _Conn:
            raise error

    else:

        async def connection_factory() -> _FailingConn:
            return _FailingConn(error)

    repository = DefinitionRepository(registry=None, connection_factory=connection_factory)
    with pytest.raises(TenantError) as raised:
        await _read(repository, method)

    assert raised.value.error_code == "tenant_store_unavailable"
    assert raised.value.code == 503
    assert "password=secret" not in str(raised.value)
    assert 'relation "secret"' not in str(raised.value)


@pytest.mark.parametrize("operation", ["get_attributes", "fetch"])
@pytest.mark.parametrize("wrapped", [False, True])
async def test_prepared_statement_connection_loss(operation: str, wrapped: bool) -> None:
    """Distinguish a closed connection from using a statement after releasing its connection."""
    prefix = f"cannot call PreparedStatement.{operation}(): the underlying connection "
    closed = asyncpg.InterfaceError(prefix + "is closed")
    error = _wrapped_error(Exception, closed) if wrapped else closed
    with pytest.raises(TenantError) as raised:
        await _repository(_FailingConn(error)).odata_enabled(STORE)
    assert raised.value.code == 503

    released = asyncpg.InterfaceError(prefix + "has been released back to the pool")
    error = _wrapped_error(Exception, released) if wrapped else released
    with pytest.raises(type(error)) as original:
        await _repository(_FailingConn(error)).odata_enabled(STORE)
    assert original.value is error


@pytest.mark.parametrize("method", ["odata_enabled", "get", "program_rows"])
@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize(
    "error_type",
    [
        asyncpg.exceptions.ClientConfigurationError,
        asyncpg.exceptions.UnsupportedClientFeatureError,
        asyncpg.InterfaceError,
    ],
)
async def test_client_errors_are_not_outages(method: str, wrapped: bool, error_type: type[Exception]) -> None:
    """Preserve both direct and wrapped client errors on all read paths."""
    cause = error_type("invalid client operation")
    error = _wrapped_error(ProviderError, cause) if wrapped else cause
    with pytest.raises(type(error)) as raised:
        await _read(_repository(_FailingConn(error)), method)

    assert raised.value is error


@pytest.mark.parametrize("method", ["odata_enabled", "get", "program_rows"])
async def test_non_outage_statement_errors_propagate(method: str) -> None:
    """A missing column is not translated into a store outage."""
    error = _wrapped_error(StatementError, UndefinedColumnError('column "secret" does not exist'))

    async def connection_factory() -> _FailingConn:
        return _FailingConn(error)

    repository = DefinitionRepository(registry=None, connection_factory=connection_factory)
    with pytest.raises(StatementError) as raised:
        await _read(repository, method)

    assert raised.value is error
