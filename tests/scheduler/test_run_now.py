"""On-demand manual runs (QSScheduler.run_now)."""

import asyncio
from datetime import datetime, timezone
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from querysource.scheduler.history import HistoryUnavailable, HistoryWriter, RunTicket
from querysource.scheduler.scheduler import QSScheduler, RunInProgress

JOB_ID = "query_foo"


class FakeHistory:
    """In-memory stand-in for RunHistory, including the writer's apply hook."""

    read_timeout = 1.0

    def __init__(self) -> None:
        self.claims: list[dict] = []
        self.statuses: dict[str, str] = {}
        self.errors: dict[str, str | None] = {}
        self.close = AsyncMock()

    async def manual_running(self, job_id: str) -> str | None:
        await asyncio.sleep(0)
        for claim in self.claims:
            run_id = claim["occurrence_id"]
            if claim["job_id"] == job_id and claim.get("trigger") == "manual" and self.statuses[run_id] == "running":
                return run_id
        return None

    async def claim(self, **kwargs) -> RunTicket:
        await asyncio.sleep(0)
        self.claims.append(kwargs)
        run_id = kwargs["occurrence_id"]
        self.statuses[run_id] = "running"
        return RunTicket(
            run_id,
            kwargs["job_id"],
            kwargs["slug"],
            kwargs["kind"],
            kwargs["scheduled_for"],
            kwargs.get("trigger", "scheduled"),
            datetime.now(timezone.utc),
        )

    async def _apply_finish(self, *, ticket, status, error, details, finished_at) -> None:
        self.statuses[ticket.run_id] = status
        self.errors[ticket.run_id] = error


@pytest.fixture
async def scheduler():
    """A scheduler with one registered query job and in-memory history."""
    instance = QSScheduler()
    instance._scheduler = instance._create_scheduler()
    instance._register_query_row(
        {
            "query_slug": "foo",
            "attributes": {"scheduler": {"schedule_type": "interval", "schedule": {"minutes": 5}}},
        }
    )
    # Run the job body without owner revalidation: it needs a real repository.
    job = instance._scheduler.get_job(JOB_ID)
    job.modify(kwargs={**job.kwargs, "owner": None})
    instance._history = FakeHistory()
    instance._writer = HistoryWriter(instance._history)
    instance._writer.start()
    yield instance
    await instance.shutdown({})


def _query(side_effect=None) -> SimpleNamespace:
    return SimpleNamespace(query=AsyncMock(side_effect=side_effect))


async def _blocked() -> None:
    await asyncio.Event().wait()


async def _settle(scheduler: QSScheduler) -> None:
    """Wait for the manual runs and their history writes."""
    await asyncio.gather(*scheduler._manual_tasks)
    await scheduler._writer._queue.join()


async def test_manual_run_executes_tracked_once(scheduler):
    query = _query()
    with patch("querysource.queries.qs.QS", return_value=query):
        ticket = await scheduler.run_now(JOB_ID, user="operator")
        await _settle(scheduler)

    query.query.assert_awaited_once()
    assert ticket.trigger == "manual"
    claim = scheduler._history.claims[0]
    assert claim["requested_by"] == "operator"
    assert claim["occurrence_id"] == ticket.run_id
    assert (claim["slug"], claim["kind"]) == ("foo", "query")
    assert scheduler._history.statuses[ticket.run_id] == "success"
    assert not scheduler._manual_tasks


async def test_second_manual_run_is_refused(scheduler):
    with patch("querysource.queries.qs.QS", return_value=_query(_blocked)):
        ticket = await scheduler.run_now(JOB_ID, user="operator")
        with pytest.raises(RunInProgress) as error:
            await scheduler.run_now(JOB_ID, user="other")

    assert error.value.run_id == ticket.run_id
    assert len(scheduler._history.claims) == 1


async def test_simultaneous_requests_start_one_run(scheduler):
    with patch("querysource.queries.qs.QS", return_value=_query(_blocked)):
        results = await asyncio.gather(
            scheduler.run_now(JOB_ID, user="a"),
            scheduler.run_now(JOB_ID, user="b"),
            return_exceptions=True,
        )

    assert sorted(type(result).__name__ for result in results) == ["RunInProgress", "RunTicket"]
    assert len(scheduler._manual_tasks) == 1


async def test_scheduled_admit_ignores_manual_run(scheduler):
    scheduler._repository = SimpleNamespace(schedule_state=AsyncMock(return_value=(True, False)))
    with patch("querysource.queries.qs.QS", return_value=_query(_blocked)):
        await scheduler.run_now(JOB_ID, user="operator")
        admission = await scheduler.admit(None, "foo", JOB_ID)

    assert isinstance(admission, RunTicket)
    assert admission.trigger == "scheduled"


@pytest.mark.parametrize("started", [True, False])
async def test_shutdown_fails_pending_manual_run(scheduler, started):
    with patch("querysource.queries.qs.QS", return_value=_query(_blocked)):
        ticket = await scheduler.run_now(JOB_ID, user="operator")
        if started:
            await asyncio.sleep(0.01)
        task = next(iter(scheduler._manual_tasks))
        await scheduler.shutdown({})

    assert task.cancelled()
    assert scheduler._history.statuses[ticket.run_id] == "failed"
    assert scheduler._history.errors[ticket.run_id] == "CancelledError: worker shutdown"


async def test_unknown_job(scheduler):
    with pytest.raises(KeyError):
        await scheduler.run_now("query_missing", user=None)


async def test_history_disabled(scheduler):
    history, scheduler._history = scheduler._history, None
    with pytest.raises(RuntimeError, match="history unavailable"):
        await scheduler.run_now(JOB_ID, user=None)
    assert not history.claims


async def test_claim_failure_starts_nothing(scheduler):
    scheduler._history.claim = Mock(side_effect=TimeoutError())
    with pytest.raises(HistoryUnavailable):
        await scheduler.run_now(JOB_ID, user=None)
    assert not scheduler._manual_tasks


async def test_shutdown_records_a_running_scheduled_job(scheduler):
    """The drain must happen after the scheduler cancels its running jobs."""
    scheduler._repository = SimpleNamespace(schedule_state=AsyncMock(return_value=(True, False)))
    job = scheduler._scheduler.get_job(JOB_ID)
    job.modify(kwargs={**job.kwargs, "guard": partial(scheduler.admit, None), "writer": scheduler._writer})
    with patch("querysource.queries.qs.QS", return_value=_query(_blocked)):
        scheduler._scheduler.start()
        scheduler._scheduler.get_job(JOB_ID).modify(next_run_time=datetime.now(timezone.utc))
        for _ in range(100):
            if scheduler._history.statuses:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.01)
        await scheduler.shutdown({})

    assert list(scheduler._history.statuses.values()) == ["failed"]
