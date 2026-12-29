"""FEAT-181: DocumentDB run-history store, with a fake asyncdb driver."""
import asyncio
import sys
import types
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from querysource.scheduler import history
from querysource.scheduler.history import (
    HistoryUnavailable,
    RunHistory,
    record_detail,
    run_details,
)

NOW = datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc)


class DuplicateKeyError(Exception):
    """Stand-in for pymongo's error."""


@pytest.fixture(autouse=True)
def fake_pymongo(monkeypatch: pytest.MonkeyPatch) -> None:
    """pymongo and motor are optional; install stand-ins."""
    errors = types.ModuleType("pymongo.errors")
    errors.DuplicateKeyError = DuplicateKeyError
    pymongo = types.ModuleType("pymongo")
    pymongo.errors = errors
    motor = types.ModuleType("motor")
    motor.motor_asyncio = types.ModuleType("motor.motor_asyncio")
    monkeypatch.setitem(sys.modules, "pymongo", pymongo)
    monkeypatch.setitem(sys.modules, "pymongo.errors", errors)
    monkeypatch.setitem(sys.modules, "motor", motor)
    monkeypatch.setitem(sys.modules, "motor.motor_asyncio", motor.motor_asyncio)


class FakeCursor:
    """Chainable find/aggregate cursor."""

    def __init__(self, documents: list[dict]) -> None:
        self.documents = documents
        self.calls: list[tuple[str, tuple]] = []

    def sort(self, *args: Any) -> "FakeCursor":
        self.calls.append(("sort", args))
        return self

    def skip(self, *args: Any) -> "FakeCursor":
        self.calls.append(("skip", args))
        return self

    def limit(self, *args: Any) -> "FakeCursor":
        self.calls.append(("limit", args))
        return self

    async def to_list(self, length: int | None = None) -> list[dict]:
        return list(self.documents)


class FakeCollection:
    """Record calls; reject a repeated ``_id`` like the real unique index."""

    def __init__(self) -> None:
        self.documents: dict[str, dict] = {}
        self.indexes: list[tuple[list, dict]] = []
        self.queries: list[Any] = []
        self.results: list[dict] = []
        self.delay = 0.0
        self.error: Exception | None = None
        self.cursor: FakeCursor | None = None

    async def _wait(self) -> None:
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error

    async def insert_one(self, document: dict) -> None:
        await self._wait()
        if document["_id"] in self.documents:
            raise DuplicateKeyError("dup")
        self.documents[document["_id"]] = document

    async def update_one(self, query: dict, update: dict) -> Any:
        document = self.documents.get(query["_id"])
        if document is None or document["status"] not in query["status"]["$in"]:
            return types.SimpleNamespace(modified_count=0)
        document.update(update["$set"])
        return types.SimpleNamespace(modified_count=1)

    async def index_information(self) -> dict:
        return {options.get("name"): {} for _, options in self.indexes}

    async def create_index(self, keys: list, **options: Any) -> None:
        await self._wait()
        self.indexes.append((keys, options))

    async def find_one(self, query: dict) -> dict | None:
        await self._wait()
        self.queries.append(query)
        return self.results[0] if self.results else None

    def find(self, query: dict) -> FakeCursor:
        self.queries.append(query)
        self.cursor = FakeCursor(self.results)
        return self.cursor

    def aggregate(self, pipeline: list) -> FakeCursor:
        self.queries.append(pipeline)
        return FakeCursor(self.results)

    async def count_documents(self, query: dict) -> int:
        await self._wait()
        return len(self.results)


class FakeDriver:
    """The parts of the asyncdb mongo driver the store uses."""

    def __init__(self, collection: FakeCollection) -> None:
        self.collection = collection
        self.built: list[tuple[str, dict]] = []
        self.connects = 0
        self.closes = 0
        self.fail_connect = False

    def __call__(self, driver: str, **kwargs: Any) -> "FakeDriver":
        self.built.append((driver, kwargs))
        return self

    async def connection(self) -> "FakeDriver":
        self.connects += 1
        if self.fail_connect:
            raise ConnectionError("down")
        return self

    async def close(self) -> None:
        self.closes += 1

    def engine(self) -> dict:
        return {"db": {"runs": self.collection}}


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> FakeDriver:
    fake = FakeDriver(FakeCollection())
    monkeypatch.setattr(history, "AsyncDB", fake)
    return fake


@pytest.fixture
def store(driver: FakeDriver) -> RunHistory:
    return RunHistory({"host": "h"}, database="db", collection="runs", ttl_days=2, claim_timeout=0.05,
                      read_timeout=0.05)


async def claim(store: RunHistory, occurrence: str = "job|t") -> Any:
    return await store.claim(occurrence_id=occurrence, job_id="job", slug="daily", kind="query",
                             owner={"schema": "troc", "table": "queries"}, scheduled_for=NOW)


def test_record_detail_noop_outside_run() -> None:
    record_detail("execute_sql", ["X"])
    assert run_details.get() is None


def test_record_detail_appends_inside_run() -> None:
    token = run_details.set({})
    try:
        record_detail("execute_sql", "A")
        record_detail("execute_sql", "B")
        assert run_details.get() == {"execute_sql": ["A", "B"]}
    finally:
        run_details.reset(token)


@pytest.mark.asyncio
async def test_claim_then_duplicate(store: RunHistory, driver: FakeDriver) -> None:
    ticket = await claim(store)
    assert ticket.run_id == "job|t" and ticket.scheduled_for == NOW
    assert await claim(store) is None

    document = driver.collection.documents["job|t"]
    assert document["status"] == "running"
    assert document["store"] == {"schema": "troc", "table": "queries"}
    assert document["created_at"] == document["started_at"]
    # One asyncdb connection for both claims, with a bounded server selection.
    assert driver.connects == 1
    assert driver.built == [("mongo", {"params": {"host": "h"}, "timeout": 0.05})]


@pytest.mark.asyncio
async def test_claim_timeout_and_errors_raise(store: RunHistory, driver: FakeDriver) -> None:
    driver.collection.delay = 1
    with pytest.raises(asyncio.TimeoutError):
        await claim(store)

    driver.collection.delay = 0
    driver.collection.error = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        await claim(store)


@pytest.mark.asyncio
async def test_failed_connect_is_closed_and_retried(store: RunHistory, driver: FakeDriver) -> None:
    driver.fail_connect = True
    with pytest.raises(ConnectionError):
        await claim(store)
    assert driver.closes == 1

    driver.fail_connect = False
    assert await claim(store) is not None
    await store.close()
    await store.close()
    assert driver.closes == 2


@pytest.mark.asyncio
async def test_ensure_indexes_ttl(store: RunHistory, driver: FakeDriver) -> None:
    assert await store.ensure_indexes() is True
    assert driver.collection.indexes[0] == ([("created_at", 1)], {"expireAfterSeconds": 2 * 86400,
                                                                  "name": "ttl_created_at"})
    assert [keys for keys, _ in driver.collection.indexes[1:]] == [
        [("job_id", 1), ("started_at", -1)],
        [("slug", 1), ("started_at", -1)],
        [("started_at", -1)],
    ]

    driver.collection.error = RuntimeError("denied")
    assert await store.ensure_indexes() is False


@pytest.mark.asyncio
async def test_reads_raise_history_unavailable(store: RunHistory, driver: FakeDriver) -> None:
    driver.collection.delay = 1
    with pytest.raises(HistoryUnavailable):
        await store.get_run("x")
    driver.fail_connect = True
    await store.close()
    with pytest.raises(HistoryUnavailable):
        await store.manual_running("job")


@pytest.mark.asyncio
async def test_list_runs_caps_page_and_reports_abandoned(store: RunHistory, driver: FakeDriver) -> None:
    stale = datetime.now(timezone.utc) - timedelta(days=30)
    # Naive datetimes, as the Mongo client returns them.
    driver.collection.results = [{"_id": "r1", "status": "running", "started_at": stale.replace(tzinfo=None)}]

    runs, total = await store.list_runs(slug="daily", status="abandoned", limit=1000)

    assert total == 1
    assert runs == [{"run_id": "r1", "status": "abandoned", "started_at": stale.isoformat()}]
    assert ("limit", (200,)) in driver.collection.cursor.calls
    assert ("sort", ("started_at", -1)) in driver.collection.cursor.calls
    clauses = driver.collection.queries[0]["$and"]
    assert clauses[0] == {"slug": "daily"}
    assert clauses[1]["$or"][0] == {"status": "abandoned"}


@pytest.mark.asyncio
async def test_last_runs_and_manual_running(store: RunHistory, driver: FakeDriver) -> None:
    driver.collection.results = [{"_id": "job", "run": {"_id": "r1", "status": "success"}}]
    assert await store.last_runs(["job"]) == {"job": {"run_id": "r1", "status": "success"}}
    assert await store.last_runs([]) == {}

    driver.collection.results = [{"_id": "r2"}]
    assert await store.manual_running("job") == "r2"
    assert driver.collection.queries[-1]["trigger"] == "manual"


def test_history_disabled_without_motor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history, "QS_SCHEDULER_HISTORY", True)
    monkeypatch.setitem(sys.modules, "motor.motor_asyncio", None)
    assert RunHistory.from_conf() is None


def test_from_conf_builds_documentdb_params(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history, "QS_SCHEDULER_HISTORY", True)
    monkeypatch.setattr(history, "DOCUMENTDB_HOSTNAME", "docdb")
    monkeypatch.setattr(history, "DOCUMENTDB_USERNAME", "svc")
    monkeypatch.setattr(history, "DOCUMENTDB_PASSWORD", "p@ss/word")

    params = RunHistory.from_conf()._params

    assert params["dbtype"] == "documentdb" and params["retryWrites"] == "false"
    assert params["password"] == "p%40ss%2Fword"
    assert params["connection_params"] == {"authSource": "admin"}

    monkeypatch.setattr(history, "DOCUMENTDB_HOSTNAME", None)
    assert RunHistory.from_conf() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["missed", "skipped"])
async def test_claim_takes_over_a_record_nobody_ran(store: RunHistory, driver: FakeDriver, status: str) -> None:
    driver.collection.documents["job|t"] = {"_id": "job|t", "status": status}
    assert await claim(store) is not None
    assert driver.collection.documents["job|t"]["status"] == "running"
    assert await claim(store) is None


@pytest.mark.asyncio
async def test_existing_ttl_index_keeps_history_enabled(store: RunHistory, driver: FakeDriver) -> None:
    assert await store.ensure_indexes() is True
    driver.collection.error = RuntimeError("IndexOptionsConflict")
    driver.collection.indexes = driver.collection.indexes[:1]

    async def reject_ttl_only(keys: list, **options: Any) -> None:
        if options.get("name"):
            raise RuntimeError("IndexOptionsConflict")

    driver.collection.create_index = reject_ttl_only
    assert await store.ensure_indexes() is True


@pytest.mark.asyncio
async def test_running_pids_asks_for_this_host(store: RunHistory, driver: FakeDriver) -> None:
    async def distinct(key: str, query: dict) -> list:
        assert (key, query) == ("pid", {"host": store.host, "status": "running"})
        return [11, 12, None]

    driver.collection.distinct = distinct
    assert await store.running_pids() == {11, 12}
