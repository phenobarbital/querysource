"""Tests for scheduler lifecycle wiring and durable pause behavior."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from apscheduler.events import EVENT_JOB_MAX_INSTANCES, EVENT_JOB_MISSED, JobSubmissionEvent

from querysource.scheduler.history import RunHistory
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


def test_paused_definition_is_registered_paused() -> None:
    """A paused scheduler definition has no next run time."""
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

    assert scheduler._scheduler.get_job(job_id).next_run_time is None
    assert scheduler._job_notify[job_id] == "slack"


@pytest.mark.asyncio
async def test_set_job_paused_durable_persists_then_pauses() -> None:
    """Durable pause updates the repository before the local job."""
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
    assert scheduler._scheduler.get_job(job_id).next_run_time is None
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


@pytest.mark.asyncio
async def test_history_index_failure_disables_history_and_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unavailable history index does not prevent scheduler startup."""
    history = SimpleNamespace(ensure_indexes=AsyncMock(return_value=False))
    monkeypatch.setattr(
        RunHistory,
        "from_conf",
        classmethod(lambda cls: history),
    )
    scheduler = QSScheduler()
    scheduler.logger = MagicMock()

    await scheduler.startup({"qs_tenant_registry": TenantRegistry()})

    assert scheduler._history is None
    assert scheduler._scheduler.running
    scheduler.logger.warning.assert_called_once()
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
