"""QSScheduler run history on DocumentDB (FEAT-181).

Logs are not relational data: runs live in a TTL-indexed DocumentDB collection,
reached through ``AsyncDB("mongo")``. Only ``RunHistory.claim`` is ever awaited
by job code; every other write goes through the fire-and-forget writer.
"""
from __future__ import annotations

import asyncio
import copy
import os
import socket
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, TypeVar
from urllib.parse import quote_plus

from asyncdb import AsyncDB
from navconfig.logging import logging

from querysource.conf import (
    DOCUMENTDB_HOSTNAME,
    DOCUMENTDB_PASSWORD,
    DOCUMENTDB_PORT,
    DOCUMENTDB_TLSFILE,
    DOCUMENTDB_USE_SSL,
    DOCUMENTDB_USERNAME,
    QS_SCHEDULER_CLAIM_TIMEOUT,
    QS_SCHEDULER_ERROR_MAX,
    QS_SCHEDULER_HISTORY,
    QS_SCHEDULER_HISTORY_COLLECTION,
    QS_SCHEDULER_HISTORY_DATABASE,
    QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT,
    QS_SCHEDULER_HISTORY_QUEUE,
    QS_SCHEDULER_HISTORY_READ_TIMEOUT,
    QS_SCHEDULER_HISTORY_TTL_DAYS,
    QS_SCHEDULER_RUN_TIMEOUT,
)

logger = logging.getLogger("QSScheduler.History")

RunStatus = Literal["running", "success", "failed", "missed", "skipped", "abandoned"]
RunTriggerType = Literal["scheduled", "manual"]

MAX_PAGE_SIZE = 200
_SCHEDULED_SLOT_MAX_ITERATIONS = 10_000

run_details: ContextVar[dict[str, Any] | None] = ContextVar("qs_run_details", default=None)

T = TypeVar("T")


class HistoryUnavailable(RuntimeError):
    """History store disabled, unreachable or too slow for a bounded read."""


@dataclass(frozen=True, slots=True)
class RunTicket:
    """An admitted run: the claim document exists in the history store."""

    run_id: str
    job_id: str
    slug: str
    kind: str
    scheduled_for: datetime
    trigger: RunTriggerType
    started_at: datetime


def record_detail(key: str, value: Any) -> None:
    """Append ``value`` under ``key`` in the active run's details; no-op outside a tracked run.

    Args:
        key: Detail name, e.g. ``execute_sql``.
        value: Value to append.
    """
    details = run_details.get()
    if details is None:
        return
    details.setdefault(key, []).append(value)


def truncate_error(exc: BaseException) -> str:
    """Return ``"<ExcType>: <message>"`` truncated to QS_SCHEDULER_ERROR_MAX.

    Args:
        exc: The failure to describe.
    """
    return f"{type(exc).__name__}: {exc}"[:QS_SCHEDULER_ERROR_MAX]


def _as_utc(value: datetime) -> datetime:
    """Return ``value`` as tz-aware UTC (the Mongo client returns naive UTC datetimes)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _stale_cutoff() -> datetime:
    """Start time before which a ``running`` document counts as abandoned."""
    return datetime.now(timezone.utc) - timedelta(seconds=QS_SCHEDULER_RUN_TIMEOUT)


class RunHistory:
    """DocumentDB-backed run history (TTL-retained). Only ``claim`` is awaited by jobs."""

    def __init__(
        self,
        params: Mapping[str, Any],
        *,
        database: str,
        collection: str = "qs_scheduler_runs",
        ttl_days: int = 90,
        claim_timeout: float = 2.0,
        read_timeout: float = 3.0,
    ) -> None:
        """Keep the settings; the connection is opened on first use.

        Args:
            params: ``AsyncDB("mongo")`` connection parameters.
            database: Database holding the runs collection.
            collection: Runs collection name.
            ttl_days: Retention, in days.
            claim_timeout: Upper bound, in seconds, for connecting plus claiming.
            read_timeout: Upper bound, in seconds, for each read.
        """
        self._params = dict(params)
        self._database = database
        self._collection_name = collection
        self._ttl_days = ttl_days
        self.claim_timeout = claim_timeout
        self.read_timeout = read_timeout
        self._driver: Any = None
        self._lock = asyncio.Lock()
        self.host = socket.gethostname()
        self.pid = os.getpid()

    @classmethod
    def from_conf(cls) -> RunHistory | None:
        """Build from configuration.

        Returns:
            The store, or None when history is disabled, not configured, or
            ``motor``/``pymongo`` are not installed.
        """
        if not QS_SCHEDULER_HISTORY:
            return None
        try:
            import motor.motor_asyncio  # noqa: F401 - availability probe
            import pymongo  # noqa: F401 - availability probe
        except ImportError:
            logger.warning("QSScheduler: run history disabled: install querysource[scheduler-history]")
            return None
        if not DOCUMENTDB_HOSTNAME:
            logger.warning("QSScheduler: run history disabled: DOCUMENTDB_HOSTNAME is not configured")
            return None
        params: dict[str, Any] = {
            "host": DOCUMENTDB_HOSTNAME,
            "port": int(DOCUMENTDB_PORT),
            "database": QS_SCHEDULER_HISTORY_DATABASE,
            "dbtype": "documentdb",
            # The documentdb DSN ignores "authsource"; it only takes extra query options.
            "connection_params": {"authSource": "admin"},
            "ssl": DOCUMENTDB_USE_SSL,
            "tlsCAFile": str(DOCUMENTDB_TLSFILE),
            # DocumentDB has no retryable writes; claims must be read where they were written.
            "retryWrites": "false",
            "readPreference": "primary",
        }
        if DOCUMENTDB_USERNAME and DOCUMENTDB_PASSWORD:
            # The driver formats credentials into the DSN without escaping them.
            params["username"] = quote_plus(str(DOCUMENTDB_USERNAME))
            params["password"] = quote_plus(str(DOCUMENTDB_PASSWORD))
        return cls(
            params,
            database=QS_SCHEDULER_HISTORY_DATABASE,
            collection=QS_SCHEDULER_HISTORY_COLLECTION,
            ttl_days=QS_SCHEDULER_HISTORY_TTL_DAYS,
            claim_timeout=QS_SCHEDULER_CLAIM_TIMEOUT,
            read_timeout=QS_SCHEDULER_HISTORY_READ_TIMEOUT,
        )

    async def _collection(self) -> Any:
        """Connect once through asyncdb and return the runs collection."""
        async with self._lock:
            if self._driver is None:
                # Without timeout= the driver waits 600 s for a dead cluster.
                driver = AsyncDB("mongo", params=dict(self._params), timeout=self.claim_timeout)
                try:
                    await driver.connection()
                except BaseException:
                    await self._close_driver(driver)
                    raise
                self._driver = driver
            return self._driver.engine()[self._database][self._collection_name]

    @staticmethod
    async def _close_driver(driver: Any) -> None:
        """Close an asyncdb driver, logging instead of raising."""
        try:
            await driver.close()
        except Exception as exc:  # noqa: BLE001 - closing must not mask anything
            logger.warning(f"QSScheduler: error closing the run history connection: {exc}")

    async def close(self) -> None:
        """Close the connection; safe when never opened. Never raises."""
        driver, self._driver = self._driver, None
        if driver is not None:
            await self._close_driver(driver)

    async def ensure_indexes(self) -> bool:
        """Create the TTL and read indexes idempotently.

        Returns:
            False when they could not be created; the caller then disables history.
        """
        indexes: tuple[tuple[list[tuple[str, int]], dict[str, Any]], ...] = (
            ([("created_at", 1)], {"expireAfterSeconds": self._ttl_days * 86400, "name": "ttl_created_at"}),
            ([("job_id", 1), ("started_at", -1)], {}),
            ([("slug", 1), ("started_at", -1)], {}),
            ([("started_at", -1)], {}),
        )

        async def create() -> None:
            collection = await self._collection()
            for keys, options in indexes:
                try:
                    await collection.create_index(keys, **options)
                except Exception as exc:
                    name = options.get("name")
                    if not name or name not in await collection.index_information():
                        raise
                    # Disabling history here would disable claims: every worker would run every job.
                    logger.warning(f"QSScheduler: keeping the existing {name} index; change it with collMod: {exc!r}")

        try:
            await asyncio.wait_for(create(), self.claim_timeout + self.read_timeout)
        except Exception as exc:  # noqa: BLE001 - history is optional
            logger.warning(f"QSScheduler: could not create run history indexes: {exc!r}")
            return False
        return True

    async def claim(
        self,
        *,
        occurrence_id: str,
        job_id: str,
        slug: str,
        kind: str,
        owner: Mapping[str, Any] | None,
        scheduled_for: datetime,
        trigger: RunTriggerType = "scheduled",
        requested_by: str | None = None,
    ) -> RunTicket | None:
        """Claim an occurrence by inserting its run document.

        Args:
            occurrence_id: Unique id of the occurrence, used as ``_id``.
            job_id: Scheduler job id.
            slug: Query slug.
            kind: ``query``, ``multi`` or ``cache``.
            owner: Tenant owner envelope, or None for the default store.
            scheduled_for: Fire time of the occurrence.
            trigger: ``scheduled`` or ``manual``.
            requested_by: User who asked for a manual run.

        Returns:
            The ticket, or None when another worker already owns the occurrence.

        Raises:
            Exception: Any other failure or a timeout; the caller applies fail-open.
        """
        now = datetime.now(timezone.utc)
        document = {
            "_id": occurrence_id,
            "job_id": job_id,
            "slug": slug,
            "kind": kind,
            "store": {"schema": (owner or {}).get("schema"), "table": (owner or {}).get("table")},
            "trigger": trigger,
            "requested_by": requested_by,
            "scheduled_for": _as_utc(scheduled_for),
            "started_at": now,
            "finished_at": None,
            "duration_ms": None,
            "status": "running",
            "error": None,
            "details": {},
            "host": self.host,
            "pid": self.pid,
            "created_at": now,
        }

        async def insert() -> bool:
            collection = await self._collection()
            from pymongo.errors import DuplicateKeyError

            try:
                await collection.insert_one(document)
            except DuplicateKeyError:
                # A busy or late worker only recorded it as missed/skipped: nobody ran it, so take it over.
                takeover = {key: value for key, value in document.items() if key != "_id"}
                result = await collection.update_one(
                    {"_id": occurrence_id, "status": {"$in": ["missed", "skipped"]}}, {"$set": takeover}
                )
                return result.modified_count == 1
            return True

        if not await asyncio.wait_for(insert(), self.claim_timeout):
            return None
        return RunTicket(
            run_id=occurrence_id,
            job_id=job_id,
            slug=slug,
            kind=kind,
            scheduled_for=document["scheduled_for"],
            trigger=trigger,
            started_at=now,
        )

    async def _read(self, operation: Callable[[Any], Awaitable[T]]) -> T:
        """Run a read against the collection, bounded by ``read_timeout``."""

        async def run() -> T:
            return await operation(await self._collection())

        try:
            return await asyncio.wait_for(run(), self.read_timeout)
        except Exception as exc:
            raise HistoryUnavailable(f"Run history read failed: {exc!r}") from exc

    async def manual_running(self, job_id: str) -> str | None:
        """Return the run_id of a manual run of ``job_id`` still in progress.

        Args:
            job_id: Scheduler job id.

        Raises:
            HistoryUnavailable: The store failed or timed out.
        """
        query = {"job_id": job_id, "trigger": "manual", "status": "running", "started_at": {"$gte": _stale_cutoff()}}
        document = await self._read(lambda collection: collection.find_one(query))
        return None if document is None else str(document["_id"])

    async def running_pids(self) -> set[int]:
        """Return the pids of this host that own a document still ``running``.

        Raises:
            HistoryUnavailable: The store failed or timed out.
        """
        query = {"host": self.host, "status": "running"}
        pids = await self._read(lambda collection: collection.distinct("pid", query))
        return {pid for pid in pids if isinstance(pid, int)}

    async def last_runs(self, job_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        """Return the latest run of each job that has one.

        Args:
            job_ids: Scheduler job ids.

        Raises:
            HistoryUnavailable: The store failed or timed out.
        """
        if not job_ids:
            return {}
        pipeline = [
            {"$match": {"job_id": {"$in": list(job_ids)}}},
            {"$sort": {"job_id": 1, "started_at": -1}},
            {"$group": {"_id": "$job_id", "run": {"$first": "$$ROOT"}}},
        ]
        groups = await self._read(lambda collection: collection.aggregate(pipeline).to_list(length=None))
        return {group["_id"]: self._present(group["run"]) for group in groups}

    async def list_runs(
        self,
        *,
        job_id: str | None = None,
        slug: str | None = None,
        status: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return one newest-first page of runs and the total number of matches.

        Args:
            job_id: Only runs of this job.
            slug: Only runs of this slug.
            status: Only runs reported with this status.
            since: Only runs started at or after this time.
            until: Only runs started at or before this time.
            limit: Page size, capped at 200.
            offset: Matches to skip.

        Raises:
            HistoryUnavailable: The store failed or timed out.
        """
        clauses: list[dict[str, Any]] = []
        if job_id is not None:
            clauses.append({"job_id": job_id})
        if slug is not None:
            clauses.append({"slug": slug})
        # "abandoned" is also computed at read time from stale "running" documents.
        if status == "running":
            clauses.append({"status": "running", "started_at": {"$gte": _stale_cutoff()}})
        elif status == "abandoned":
            stale = {"status": "running", "started_at": {"$lt": _stale_cutoff()}}
            clauses.append({"$or": [{"status": "abandoned"}, stale]})
        elif status is not None:
            clauses.append({"status": status})
        if since is not None:
            clauses.append({"started_at": {"$gte": _as_utc(since)}})
        if until is not None:
            clauses.append({"started_at": {"$lte": _as_utc(until)}})
        query: dict[str, Any] = {"$and": clauses} if clauses else {}
        limit = max(1, min(limit, MAX_PAGE_SIZE))
        offset = max(0, offset)

        async def page(collection: Any) -> tuple[list[Any], int]:
            cursor = collection.find(query).sort("started_at", -1).skip(offset).limit(limit)
            return await cursor.to_list(length=limit), await collection.count_documents(query)

        documents, total = await self._read(page)
        return [self._present(document) for document in documents], total

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        """Return one run, or None when it does not exist.

        Args:
            run_id: The run's id.

        Raises:
            HistoryUnavailable: The store failed or timed out.
        """
        document = await self._read(lambda collection: collection.find_one({"_id": run_id}))
        return None if document is None else self._present(document)

    async def _apply_finish(
        self,
        ticket: RunTicket,
        status: str,
        error: str | None,
        details: dict[str, Any],
        finished_at: datetime,
    ) -> None:
        """Apply a terminal update for a claimed run."""
        duration_ms = int((_as_utc(finished_at) - _as_utc(ticket.started_at)).total_seconds() * 1000)
        await (await self._collection()).update_one(
            {"_id": ticket.run_id},
            {
                "$set": {
                    "status": status,
                    "error": error,
                    "details": details,
                    "finished_at": _as_utc(finished_at),
                    "duration_ms": duration_ms,
                }
            },
        )

    async def _apply_skipped(self, **payload: Any) -> None:
        """Insert a missed or skipped occurrence unless it already exists."""
        now = datetime.now(timezone.utc)
        scheduled_for = _as_utc(payload["scheduled_for"])
        owner = payload.get("owner") or {}
        document = {
            "_id": payload["occurrence_id"],
            "job_id": payload["job_id"],
            "slug": payload["slug"],
            "kind": payload["kind"],
            "store": {"schema": owner.get("schema"), "table": owner.get("table")},
            "trigger": "scheduled",
            "requested_by": None,
            "scheduled_for": scheduled_for,
            "started_at": scheduled_for,
            "finished_at": scheduled_for,
            "duration_ms": None,
            "status": payload["status"],
            "error": None,
            "details": {},
            "host": self.host,
            "pid": self.pid,
            "created_at": now,
        }
        await (await self._collection()).update_one(
            {"_id": payload["occurrence_id"]}, {"$setOnInsert": document}, upsert=True
        )

    async def _apply_abandon_local(self, host: str, dead_pids: list[int]) -> None:
        """Mark this host's running documents for dead processes as abandoned."""
        await (await self._collection()).update_many(
            {"host": host, "pid": {"$in": dead_pids}, "status": "running"},
            {"$set": {"status": "abandoned", "finished_at": datetime.now(timezone.utc)}},
        )

    @staticmethod
    def _present(doc: Mapping[str, Any]) -> dict[str, Any]:
        """Serialize a document for the API; report a stale ``running`` run as ``abandoned``."""
        run = dict(doc)
        run["run_id"] = str(run.pop("_id"))
        started_at = run.get("started_at")
        if run.get("status") == "running" and started_at is not None and _as_utc(started_at) < _stale_cutoff():
            run["status"] = "abandoned"
        return {key: _as_utc(value).isoformat() if isinstance(value, datetime) else value for key, value in run.items()}


class HistoryWriter:
    """Per-worker bounded queue and one background drain task."""

    def __init__(self, history: RunHistory, *, maxsize: int = QS_SCHEDULER_HISTORY_QUEUE) -> None:
        """Create a writer for ``history`` with a bounded event queue."""
        self._history = history
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task | None = None
        self.dropped = 0

    def start(self) -> None:
        """Start the drain task on the running loop, if it is not already active."""
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run())

    def _put(self, kind: str, payload: dict[str, Any]) -> None:
        """Enqueue without blocking; drop and count when the queue is full."""
        try:
            self._queue.put_nowait((kind, payload))
        except asyncio.QueueFull:
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 100 == 0:
                logger.warning("QSScheduler: dropped %d history events; queue is full", self.dropped)

    def finish(
        self,
        ticket: RunTicket,
        *,
        status: RunStatus,
        error: str | None,
        details: Mapping[str, Any],
    ) -> None:
        """Enqueue the terminal update for ``ticket``."""
        self._put(
            "finish",
            {
                "ticket": ticket,
                "status": status,
                "error": error,
                "details": dict(details),
                "finished_at": datetime.now(timezone.utc),
            },
        )

    def skipped(
        self,
        *,
        occurrence_id: str,
        job_id: str,
        slug: str,
        kind: str,
        owner: Mapping[str, Any] | None,
        scheduled_for: datetime,
        status: Literal["missed", "skipped"],
    ) -> None:
        """Enqueue an insert-if-absent terminal document."""
        self._put(
            "skipped",
            {
                "occurrence_id": occurrence_id,
                "job_id": job_id,
                "slug": slug,
                "kind": kind,
                "owner": owner,
                "scheduled_for": scheduled_for,
                "status": status,
            },
        )

    def abandon_local(self, host: str, dead_pids: Sequence[int]) -> None:
        """Enqueue an update for this host's running documents with dead pids."""
        self._put("abandon_local", {"host": host, "dead_pids": list(dead_pids)})

    async def _run(self) -> None:
        """Drain events forever, bounding and swallowing each store operation."""
        while True:
            kind, payload = await self._queue.get()
            try:
                apply = getattr(self._history, f"_apply_{kind}")
                await asyncio.wait_for(apply(**payload), self._history.read_timeout)
            except Exception as exc:  # noqa: BLE001 - writer errors never reach callers
                logger.error("QSScheduler: history %s failed: %s", kind, exc, exc_info=True)
            finally:
                self._queue.task_done()

    async def drain(self, timeout: float = QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT) -> None:
        """Flush pending writes for at most ``timeout`` and stop the drain task."""
        try:
            await asyncio.wait_for(self._queue.join(), timeout)
        except Exception as exc:  # noqa: BLE001 - shutdown never raises
            if not isinstance(exc, asyncio.TimeoutError):
                logger.error("QSScheduler: history drain failed: %s", exc, exc_info=True)
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            # gather absorbs the drain task's cancellation, not a cancellation of drain() itself.
            await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def tracked_run(admission: RunTicket | bool, writer: HistoryWriter | None):
    """Track a claimed run and enqueue its finish update without awaiting it."""
    if not isinstance(admission, RunTicket) or writer is None:
        yield
        return
    token = run_details.set({})
    try:
        yield
    except BaseException as exc:
        # The alert is sent after this block; let it name the occurrence that failed.
        exc.scheduled_for = admission.scheduled_for
        writer.finish(admission, status="failed", error=truncate_error(exc), details=run_details.get() or {})
        raise
    else:
        writer.finish(admission, status="success", error=None, details=run_details.get() or {})
    finally:
        run_details.reset(token)


def _latest_fire(trigger: Any, start: datetime, now: datetime) -> tuple[datetime | None, bool]:
    """Walk from ``start`` to ``now``; return the last fire time and whether the walk hit its cap."""
    latest = None
    fire_time = trigger.get_next_fire_time(None, start)
    for _ in range(_SCHEDULED_SLOT_MAX_ITERATIONS):
        if fire_time is None or fire_time > now:
            return latest, False
        latest = fire_time
        fire_time = trigger.get_next_fire_time(fire_time, fire_time + timedelta(microseconds=1))
    return latest, True


def scheduled_slot(trigger: Any, now: datetime, *, lookback: timedelta) -> datetime:
    """Return the latest trigger fire time at or before ``now``.

    Args:
        trigger: An APScheduler trigger implementing ``get_next_fire_time``.
        now: The current timezone-aware datetime.
        lookback: Maximum interval to search backwards from ``now``.

    Returns:
        The latest fire time at or before ``now``, or ``now`` truncated to the
        second when no fire falls within the lookback window.
    """
    if getattr(trigger, "jitter", None):
        # Jitter is random per call; workers must agree on the nominal slot.
        trigger = copy.copy(trigger)
        trigger.jitter = None
    # Start small and widen: walking a whole day of a per-second schedule blocks the event loop.
    empty = timedelta(0)
    too_dense: timedelta | None = None
    window = min(lookback, timedelta(minutes=1))
    while True:
        latest, capped = _latest_fire(trigger, now - window, now)
        if latest is not None and not capped:
            return latest
        if capped:
            too_dense = window
        elif window >= lookback:
            break
        else:
            empty = window
        if too_dense is None:
            window = min(window * 8, lookback)
        elif too_dense - empty > timedelta(microseconds=1):
            window = empty + (too_dense - empty) / 2
        else:
            break
    logger.debug("QSScheduler: no scheduled fire time found at %s", now)
    return now.replace(microsecond=0)


def occurrence_id(job_id: str, slot: datetime) -> str:
    """Return the stable occurrence key for a scheduler job and fire slot."""
    return f"{job_id}|{slot.astimezone(timezone.utc).isoformat()}"
