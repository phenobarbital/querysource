"""DefinitionRepository.odata_enabled: one bound query for every published definition."""

from __future__ import annotations

import datetime
import logging
from typing import Any

import pytest

from querysource.repositories.definitions import DefinitionRepository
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


def _repository(conn: _Conn) -> DefinitionRepository:
    """Return a repository over the stub connection."""

    async def connection_factory() -> _Conn:
        return conn

    return DefinitionRepository(registry=None, connection_factory=connection_factory)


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
