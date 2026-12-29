"""FEAT-181 integration: one occurrence runs once across scheduler instances.

Real schedulers, job callable, claim and writer. The query and the definitions
table are fakes; the history collection is an in-process fake, or a disposable
MongoDB when ``QS_TEST_MONGO_URL`` is set (needs ``motor`` and ``pymongo``).
"""
import asyncio
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest

from querysource.scheduler import history
from querysource.scheduler.history import HistoryWriter, RunHistory
from querysource.scheduler.scheduler import QSScheduler

REAL_MONGO = os.environ.get("QS_TEST_MONGO_URL")
SLUG = "daily"
ROW_SCHEDULE = {"schedule_type": "interval", "schedule": {"hours": 1}}


class FakeDuplicateKeyError(Exception):
    """Stand-in for pymongo's error when pymongo is not installed."""


class FakeRunsCollection:
    """The collection operations the run path uses, with a unique ``_id``."""

    def __init__(self, duplicate_error: type[Exception]) -> None:
        self.documents: dict[str, dict] = {}
        self.duplicate_error = duplicate_error
        self.hang_inserts = False
        self.hang_updates = False
        self.rejected = 0

    async def insert_one(self, document: dict) -> None:
        if self.hang_inserts:
            await asyncio.Event().wait()
        await asyncio.sleep(0)
        if document["_id"] in self.documents:
            self.rejected += 1
            raise self.duplicate_error("duplicate _id")
        self.documents[document["_id"]] = dict(document)

    async def update_one(self, query: dict, update: dict, upsert: bool = False) -> Any:
        if self.hang_updates:
            await asyncio.Event().wait()
        document = self.documents.get(query["_id"])
        wanted = query.get("status", {}).get("$in")
        if document is None or (wanted is not None and document["status"] not in wanted):
            return types.SimpleNamespace(modified_count=0)
        document.update(update.get("$set", {}))
        return types.SimpleNamespace(modified_count=1)

    async def all(self) -> list[dict]:
        return list(self.documents.values())


class MongoRunsCollection:
    """A throwaway collection on a real MongoDB."""

    def __init__(self, collection: Any) -> None:
        self.collection = collection
        self.insert_one = collection.insert_one
        self.update_one = collection.update_one

    async def all(self) -> list[dict]:
        return await self.collection.find({}).to_list(length=None)


class FakeDriver:
    """The parts of the asyncdb mongo driver ``RunHistory`` uses."""

    def __init__(self, collection: Any) -> None:
        self.collection = collection

    async def connection(self) -> None:
        return None

    async def close(self) -> None:
        return None

    def engine(self) -> dict:
        return {"db": {"runs": self.collection}}


class FakeDefinitions:
    """The stored definition, shared by every worker."""

    def __init__(self) -> None:
        self.paused: set[str] = set()
        self.reads = 0

    async def schedule_state(self, store: Any, slug: str) -> tuple[bool, bool]:
        self.reads += 1
        return True, slug in self.paused

    async def set_schedule_paused(self, store: Any, slug: str, *, paused: bool, user: str | None,
                                  reason: str | None = None) -> bool:
        (self.paused.add if paused else self.paused.discard)(slug)
        return True


class Cluster:
    """Two independent schedulers sharing the definitions and the history collection."""

    def __init__(self, collection: Any, *, claim_timeout: float = 2.0) -> None:
        self.collection = collection
        self.definitions = FakeDefinitions()
        self.executions = 0
        self.workers = [self._worker(collection, claim_timeout) for _ in range(2)]

    def _worker(self, collection: Any, claim_timeout: float) -> QSScheduler:
        worker = QSScheduler()
        worker._scheduler = worker._create_scheduler()
        worker._repository = self.definitions
        worker._history = RunHistory(
            {}, database="db", collection="runs", claim_timeout=claim_timeout, read_timeout=0.2
        )
        worker._history._driver = FakeDriver(collection)
        worker._writer = HistoryWriter(worker._history)
        worker._writer.start()
        return worker

    def register(self, fire_in: float) -> str:
        """Register the same job on every worker, first firing ``fire_in`` seconds from now."""
        start = datetime.now(timezone.utc) + timedelta(seconds=fire_in)
        schedule = {**ROW_SCHEDULE["schedule"], "start_date": start, "timezone": "UTC"}
        row = {"query_slug": SLUG, "attributes": {"scheduler": {**ROW_SCHEDULE, "schedule": schedule}}}
        for worker in self.workers:
            job_id = worker._register_query_row(row)
            job = worker._scheduler.get_job(job_id)
            # No tenant registry here, so skip owner revalidation.
            job.modify(kwargs={**job.kwargs, "owner": None})
        return job_id

    async def close(self) -> None:
        for worker in self.workers:
            await worker.shutdown({})


@pytest.fixture(params=["fake", pytest.param("mongo", marks=pytest.mark.skipif(
    not REAL_MONGO, reason="QS_TEST_MONGO_URL is not set"))])
async def cluster(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    """Two schedulers over a fake or a real history collection."""
    client = None
    if request.param == "mongo":
        motor = pytest.importorskip("motor.motor_asyncio")
        client = motor.AsyncIOMotorClient(REAL_MONGO)
        database = client[f"qs_test_{uuid4().hex}"]
        collection: Any = MongoRunsCollection(database["runs"])
    else:
        errors = types.ModuleType("pymongo.errors")
        errors.DuplicateKeyError = FakeDuplicateKeyError
        pymongo = types.ModuleType("pymongo")
        pymongo.errors = errors
        monkeypatch.setitem(sys.modules, "pymongo", pymongo)
        monkeypatch.setitem(sys.modules, "pymongo.errors", errors)
        collection = FakeRunsCollection(FakeDuplicateKeyError)

    instance = Cluster(collection)

    class _Query:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def query(self) -> list:
            instance.executions += 1
            return [[], None]

    monkeypatch.setattr("querysource.queries.qs.QS", _Query)
    # The store used by shutdown's close(); no real connection is ever opened.
    monkeypatch.setattr(history, "AsyncDB", lambda *args, **kwargs: FakeDriver(collection))
    yield instance
    await instance.close()
    if client is not None:
        await client.drop_database(database.name)
        client.close()


async def _until(condition: Any, timeout: float = 6.0) -> None:
    """Poll ``condition`` until true or fail."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.02)


async def _flush(cluster: Cluster) -> None:
    for worker in cluster.workers:
        await asyncio.wait_for(worker._writer._queue.join(), 2)


async def test_single_execution_two_schedulers(cluster: Cluster) -> None:
    cluster.register(fire_in=0.5)
    for worker in cluster.workers:
        worker._scheduler.start()

    await _until(lambda: cluster.definitions.reads == 2 and cluster.executions >= 1)
    await asyncio.sleep(0.3)
    await _flush(cluster)

    documents = await cluster.collection.all()
    assert cluster.executions == 1
    assert [document["status"] for document in documents] == ["success"]
    if isinstance(cluster.collection, FakeRunsCollection):
        # Both workers claimed; the store refused one of them.
        assert cluster.collection.rejected == 1


async def test_durable_pause_across_instances(cluster: Cluster) -> None:
    job_id = cluster.register(fire_in=3600)
    first, second = cluster.workers
    for worker in cluster.workers:
        worker._scheduler.start()

    assert await first.set_job_paused_durable(job_id, True, user="operator")
    assert await second.admit(None, SLUG, job_id) is False
    assert await cluster.collection.all() == []
    assert second._scheduler.get_job(job_id).next_run_time is not None

    assert await first.set_job_paused_durable(job_id, False, user="operator")
    assert await second.admit(None, SLUG, job_id)


async def test_history_hang_does_not_block(cluster: Cluster) -> None:
    if not isinstance(cluster.collection, FakeRunsCollection):
        pytest.skip("a hang can only be injected into the fake collection")
    job_id = cluster.register(fire_in=3600)
    first, second = cluster.workers
    loop = asyncio.get_running_loop()

    # The claim hangs: the job runs untracked once the claim timeout passes.
    cluster.collection.hang_inserts = True
    job = first._scheduler.get_job(job_id)
    started = loop.time()
    await job.func(**job.kwargs)
    elapsed = loop.time() - started
    assert cluster.executions == 1
    assert 1.9 <= elapsed < 3.0
    assert cluster.collection.documents == {}

    # The finish write hangs: the job does not wait for it.
    cluster.collection.hang_inserts = False
    cluster.collection.hang_updates = True
    job = second._scheduler.get_job(job_id)
    started = loop.time()
    await job.func(**job.kwargs)
    assert loop.time() - started < 0.5
    assert cluster.executions == 2
