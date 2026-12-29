"""Repository contracts for durable scheduler pause state."""

import json

import pytest

from querysource.repositories import DefinitionRepository
from querysource.tenants import QueryIdentity, QueryStore


def _store() -> QueryStore:
    return QueryStore(
        database_namespace="localhost:5432/querysource",
        schema="tenant1",
        table="queries",
        has_program_slug=False,
        columns=frozenset({"query_slug", "attributes", "description"}),
    )


class _FakeConnection:
    """Capture repository SQL and return configured rows."""

    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows = rows or []
        self.calls: list[tuple[str, str, tuple]] = []

    async def fetch_one(self, sql: str, *args: object) -> dict | None:
        self.calls.append(("fetch_one", sql, args))
        return self.rows[0] if self.rows else None

    async def transaction(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def __aenter__(self) -> "_FakeConnection":
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False


def _factory(connection: _FakeConnection):
    async def connection_factory() -> _FakeConnection:
        return connection

    return connection_factory


@pytest.mark.asyncio
async def test_schedule_state_reads_presence_and_pause() -> None:
    store = _store()
    connection = _FakeConnection([{"paused": True}])
    repo = DefinitionRepository(registry=None, connection_factory=_factory(connection))

    assert await repo.schedule_state(store, "paused_slug") == (True, True)
    assert "COALESCE((attributes->'scheduler'->>'paused')::boolean, false)" in connection.calls[0][1]

    missing = _FakeConnection()
    missing_repo = DefinitionRepository(registry=None, connection_factory=_factory(missing))
    assert await missing_repo.schedule_state(store, "missing_slug") == (False, False)


@pytest.mark.asyncio
async def test_set_schedule_paused_is_atomic_and_returns_presence() -> None:
    store = _store()
    connection = _FakeConnection([{"?column?": 1}])
    repo = DefinitionRepository(registry=None, connection_factory=_factory(connection))

    assert await repo.set_schedule_paused(store, "slug", paused=True, user="alice", reason="maintenance") is True
    call = connection.calls[0]
    payload = json.loads(call[2][0])
    assert payload["paused"] is True
    assert payload["paused_by"] == "alice"
    assert payload["pause_reason"] == "maintenance"
    assert "jsonb_set" in call[1]
    assert "COALESCE(attributes->'scheduler', '{}'::jsonb) || $1::jsonb" in call[1]

    resume = _FakeConnection([{"?column?": 1}])
    resume_repo = DefinitionRepository(registry=None, connection_factory=_factory(resume))
    assert await resume_repo.set_schedule_paused(store, "slug", paused=False, user="bob", reason="ignored") is True
    resume_payload = json.loads(resume.calls[0][2][0])
    assert resume_payload["paused"] is False
    assert resume_payload["paused_by"] == "bob"
    assert resume_payload["pause_reason"] is None

    missing = _FakeConnection()
    missing_repo = DefinitionRepository(registry=None, connection_factory=_factory(missing))
    assert await missing_repo.set_schedule_paused(store, "missing", paused=False, user=None) is False


@pytest.mark.asyncio
async def test_patch_preserves_pause_keys_when_attributes_omits_them() -> None:
    store = _store()
    row = {
        "query_slug": "slug",
        "attributes": {
            "scheduler": {
                "paused": True,
                "paused_by": "alice",
                "paused_at": "2026-12-29T10:00:00+00:00",
                "pause_reason": "maintenance",
            }
        },
        "description": "old",
    }
    connection = _FakeConnection([row])
    repo = DefinitionRepository(registry=None, connection_factory=_factory(connection))
    payload = {"attributes": '{"scheduler": {"schedule": {}}}'}

    await repo.patch(QueryIdentity(store=store, slug="slug"), payload)

    update = next(call for call in connection.calls if "UPDATE" in call[1])
    attributes = update[2][0]
    assert attributes["scheduler"]["paused"] is True
    assert attributes["scheduler"]["pause_reason"] == "maintenance"
    assert attributes["scheduler"]["schedule"] == {}
    assert payload["attributes"] == '{"scheduler": {"schedule": {}}}'
