"""Tests for scheduler lifecycle wiring and durable pause behavior."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from apscheduler.events import EVENT_JOB_MAX_INSTANCES, EVENT_JOB_MISSED, JobSubmissionEvent

from querysource.scheduler.history import RunHistory, RunTicket
from querysource.scheduler.scheduler import QSScheduler
from querysource.tenants import TenantRegistry


def _scheduler_with_jobs() -> QSScheduler:
    """Build a scheduler with an unstarted APScheduler instance."""
    scheduler = QSScheduler.__new__(QSScheduler)
    scheduler.logger = MagicMock()
    scheduler._timezone = "UTC"
    scheduler._notification_manager = MagicMock()
    scheduler._registry = TenantRegistry()
    scheduler._scheduler = scheduler._create_scheduler()
    scheduler._job_notify = {}
    scheduler._writer = None
    scheduler._history = None
    return scheduler


def test_paused_definition_keeps_firing() -> None:
    """A paused definition stays scheduled so the worker notices a resume."""
    scheduler = _scheduler_with_jobs()
    row = {
        "query_slug": "paused_query",
        "attributes": {
            "scheduler": {
                "schedule_type": "interval",
                "schedule": {"minutes": 5},
                "paused": True,
                "notify": "slack",
            }
        },
    }

    job_id = scheduler._register_query_row(row)

    # Pending jobs have no next_run_time attribute; a paused one has it set to None.
    assert getattr(scheduler._scheduler.get_job(job_id), "next_run_time", "pending") is not None
    assert scheduler._job_notify[job_id] == "slack"


@pytest.mark.asyncio
async def test_set_job_paused_durable_persists_only() -> None:
    """Durable pause lives on the definition; the local job keeps firing."""
    scheduler = _scheduler_with_jobs()
    job_id = scheduler._register_query_row(
        {
            "query_slug": "daily",
            "attributes": {
                "scheduler": {
                    "schedule_type": "interval",
                    "schedule": {"minutes": 5},
                }
            },
        }
    )
    scheduler._repository = MagicMock()
    scheduler._repository.set_schedule_paused = AsyncMock(return_value=True)

    assert await scheduler.set_job_paused_durable(job_id, True, user="operator", reason="maintenance")

    scheduler._repository.set_schedule_paused.assert_awaited_once_with(
        scheduler._registry.resolve(),
        "daily",
        paused=True,
        user="operator",
        reason="maintenance",
    )
    assert getattr(scheduler._scheduler.get_job(job_id), "next_run_time", "pending") is not None
    assert await scheduler.set_job_paused_durable("missing", True, user="operator") is False


def test_skipped_listener_enqueues_history_event() -> None:
    """MISSED events are converted to a single queued skipped record."""
    scheduler = _scheduler_with_jobs()
    job_id = scheduler._register_query_row(
        {
            "query_slug": "missed_query",
            "attributes": {
                "scheduler": {
                    "schedule_type": "interval",
                    "schedule": {"minutes": 5},
                }
            },
        }
    )
    scheduler._writer = MagicMock()
    scheduled_for = datetime.now(timezone.utc)
    event = SimpleNamespace(
        code=EVENT_JOB_MISSED,
        job_id=job_id,
        scheduled_run_time=scheduled_for,
    )

    scheduler._on_job_skipped(event)

    scheduler._writer.skipped.assert_called_once()
    payload = scheduler._writer.skipped.call_args.kwargs
    assert payload["job_id"] == job_id
    assert payload["slug"] == "missed_query"
    assert payload["status"] == "missed"


class _FlakyHistory(RunHistory):
    """A store that is down until ``up`` is set; claims are recorded in memory."""

    def __init__(self) -> None:
        super().__init__({}, database="db")
        self.up = False
        self.attempts = 0
        self.documents: dict[str, str] = {}

    async def ensure_indexes(self) -> bool:
        self.attempts += 1
        return self.up

    async def running_pids(self) -> set[int]:
        return set()

    async def claim(self, *, occurrence_id, job_id, slug, kind, owner, scheduled_for, **_):
        if not self.up:
            raise ConnectionError("store down")
        if occurrence_id in self.documents:
            return None
        self.documents[occurrence_id] = "running"
        return RunTicket(occurrence_id, job_id, slug, kind, scheduled_for, "scheduled", scheduled_for)

    async def _apply_finish(self, ticket, status, error, details, finished_at) -> None:
        self.documents[ticket.run_id] = status


async def _start_with_history(monkeypatch: pytest.MonkeyPatch, history: RunHistory) -> tuple[QSScheduler, str]:
    """Start a scheduler over ``history`` with one registered job, as startup() loads it."""
    monkeypatch.setattr(RunHistory, "from_conf", classmethod(lambda cls: history))
    row = {
        "query_slug": "daily",
        "attributes": {"scheduler": {"schedule_type": "interval", "schedule": {"hours": 1}, "notify": "none"}},
    }
    repository = MagicMock()
    repository.schedulable = AsyncMock(return_value=[row])
    repository.schedule_state = AsyncMock(return_value=(True, False))
    scheduler = QSScheduler()
    scheduler.logger = MagicMock()
    await scheduler.startup({"qs_tenant_registry": TenantRegistry(), "qs_definition_repository": repository})
    return scheduler, scheduler._scheduler.get_jobs()[0].id


@pytest.mark.asyncio
async def test_history_down_at_startup_recovers_without_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Jobs run untracked with an alert while the store is down, and are claimed once it is back."""
    monkeypatch.setattr("querysource.scheduler.scheduler._HISTORY_RETRY_INITIAL", 0.01)
    executions = []

    class _Query:
        def __init__(self, **kwargs) -> None:
            pass

        async def query(self) -> list:
            executions.append(1)
            return [[], None]

    monkeypatch.setattr("querysource.queries.qs.QS", _Query)
    history = _FlakyHistory()
    scheduler, job_id = await _start_with_history(monkeypatch, history)
    try:
        assert scheduler._scheduler.running
        scheduler._alerts.warn_history_unavailable = MagicMock()
        job = scheduler._scheduler.get_job(job_id)

        await job.func(**{**job.kwargs, "owner": None})
        assert len(executions) == 1
        assert history.documents == {}
        scheduler._alerts.warn_history_unavailable.assert_called_once_with(job_id, "daily")

        history.up = True
        await asyncio.wait_for(scheduler._history_retry, 2)
        assert history.attempts >= 2

        # The job registered during the outage is claimed once and its run is finished.
        await job.func(**{**job.kwargs, "owner": None})
        await job.func(**{**job.kwargs, "owner": None})
        await asyncio.wait_for(scheduler._writer._queue.join(), 2)
        assert len(executions) == 2
        assert list(history.documents.values()) == ["success"]
    finally:
        await scheduler.shutdown({})


@pytest.mark.asyncio
async def test_shutdown_stops_the_history_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker whose store never came back still shuts down cleanly."""
    scheduler, _ = await _start_with_history(monkeypatch, _FlakyHistory())
    assert not scheduler._history_retry.done()

    await asyncio.wait_for(scheduler.shutdown({}), 2)

    assert scheduler._history_retry.cancelled()


@pytest.mark.asyncio
async def test_history_up_at_startup_needs_no_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    history = _FlakyHistory()
    history.up = True
    scheduler, _ = await _start_with_history(monkeypatch, history)

    assert scheduler._history_retry is None
    assert history.attempts == 1
    await scheduler.shutdown({})


@pytest.mark.asyncio
async def test_shutdown_drains_writer_and_closes_history() -> None:
    """Shutdown flushes history before closing the history connection."""
    scheduler = _scheduler_with_jobs()
    scheduler._writer = SimpleNamespace(drain=AsyncMock())
    scheduler._history = SimpleNamespace(close=AsyncMock())
    scheduler._scheduler = SimpleNamespace(running=False)

    await scheduler.shutdown({})

    scheduler._writer.drain.assert_awaited_once()
    scheduler._history.close.assert_awaited_once()


def test_max_instances_event_records_skipped_runs() -> None:
    """APScheduler's real MAX_INSTANCES event carries a list of run times."""
    scheduler = _scheduler_with_jobs()
    job_id = scheduler._register_query_row(
        {
            "query_slug": "busy_query",
            "attributes": {"scheduler": {"schedule_type": "interval", "schedule": {"minutes": 5}}},
        }
    )
    scheduler._writer = MagicMock()
    run_time = datetime.now(timezone.utc)

    scheduler._on_job_skipped(JobSubmissionEvent(EVENT_JOB_MAX_INSTANCES, job_id, "default", [run_time]))

    scheduler._writer.skipped.assert_called_once()
    assert scheduler._writer.skipped.call_args.kwargs["status"] == "skipped"
    assert scheduler._writer.skipped.call_args.kwargs["scheduled_for"] == run_time


class _SharedDefinitions:
    """The pause flag as every worker sees it in the database."""

    def __init__(self) -> None:
        self.paused: set[str] = set()

    async def schedule_state(self, store, slug):
        return True, slug in self.paused

    async def paused_slugs(self, store):
        return set(self.paused)

    async def set_schedule_paused(self, store, slug, *, paused, user, reason=None):
        (self.paused.add if paused else self.paused.discard)(slug)
        return True


@pytest.mark.asyncio
async def test_pause_and_resume_reach_every_worker() -> None:
    """Pause and resume served by one worker apply to the other, for all jobs of the slug."""
    definitions = _SharedDefinitions()
    row = {
        "query_slug": "daily",
        "attributes": {"scheduler": {"schedule_type": "interval", "schedule": {"minutes": 5}}},
    }
    first, second = _scheduler_with_jobs(), _scheduler_with_jobs()
    for worker in (first, second):
        worker._repository = definitions
        job_id = worker._register_query_row(row)
    job = second._scheduler.get_job(job_id)

    await first.set_job_paused_durable(job_id, True, user="operator")
    assert await second.admit(None, "daily", job_id) is False
    assert await second.paused_job_ids([job]) == {job_id}

    await first.set_job_paused_durable(job_id, False, user="operator")
    assert await second.admit(None, "daily", job_id) is True
    assert await second.paused_job_ids([job]) == set()


@pytest.mark.asyncio
async def test_paused_job_ids_survives_a_failed_read() -> None:
    scheduler = _scheduler_with_jobs()
    job_id = scheduler._register_query_row(
        {"query_slug": "daily", "attributes": {"scheduler": {"schedule_type": "interval", "schedule": {"minutes": 5}}}}
    )
    scheduler._repository = MagicMock()
    scheduler._repository.paused_slugs = AsyncMock(side_effect=RuntimeError("db down"))

    assert await scheduler.paused_job_ids([scheduler._scheduler.get_job(job_id)]) == set()
