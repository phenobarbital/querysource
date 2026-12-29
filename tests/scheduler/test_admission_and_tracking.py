"""Admission and run tracking for scheduled jobs."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from querysource.scheduler.history import RunTicket
from querysource.scheduler.jobs import cache_refresh_job, scheduled_multiqs_job, scheduled_query_job
from querysource.scheduler.scheduler import QSScheduler, _kind_of


@pytest.fixture
def setup_scheduler():
    """Provide a scheduler with isolated repository and history dependencies."""
    scheduler = QSScheduler()
    scheduler._repository = SimpleNamespace(schedule_state=AsyncMock(return_value=(True, False)))
    scheduler._history = SimpleNamespace(claim=AsyncMock())
    scheduler._scheduler = SimpleNamespace(get_job=Mock(return_value=SimpleNamespace(trigger=Mock(), kwargs={})))
    return scheduler


def ticket():
    """Build a ticket for a single scheduled occurrence."""
    now = datetime.now(timezone.utc)
    return RunTicket("run", "query_foo", "foo", "query", now, "scheduled", now)


async def test_claim_once(setup_scheduler):
    scheduler = setup_scheduler
    run = ticket()
    scheduler._history.claim.side_effect = [run, None]
    with patch("querysource.scheduler.scheduler.scheduled_slot", return_value=run.scheduled_for):
        assert await scheduler.admit(None, "foo", "query_foo") is run
        assert await scheduler.admit(None, "foo", "query_foo") is False
    assert scheduler._history.claim.await_args_list[0] == scheduler._history.claim.await_args_list[1]


@pytest.mark.parametrize("state,removed", [((False, False), True), ((True, True), False)])
async def test_inactive_skips_claim(setup_scheduler, state, removed):
    scheduler = setup_scheduler
    scheduler._repository.schedule_state.return_value = state
    scheduler.remove_job = Mock()
    scheduler.set_job_paused = Mock()
    store = SimpleNamespace(schema="public", table="queries")
    assert await scheduler.admit(store, "foo", "query_foo") is False
    assert scheduler.remove_job.called is removed
    scheduler.set_job_paused.assert_not_called()
    scheduler._history.claim.assert_not_awaited()


@pytest.mark.parametrize("error", [RuntimeError("down"), TimeoutError()])
async def test_claim_failure_is_open(setup_scheduler, error, caplog):
    scheduler = setup_scheduler
    scheduler._history.claim.side_effect = error
    scheduler._alerts = SimpleNamespace(warn_history_unavailable=Mock())
    with patch("querysource.scheduler.scheduler.scheduled_slot", return_value=ticket().scheduled_for):
        assert await scheduler.admit(None, "foo", "query_foo") is True
    scheduler._alerts.warn_history_unavailable.assert_called_once_with("query_foo", "foo")
    assert "claim failed" in caplog.text


@pytest.mark.parametrize(
    "job,target",
    [
        (scheduled_query_job, "querysource.queries.qs.QS"),
        (scheduled_multiqs_job, "querysource.queries.MultiQS"),
        (cache_refresh_job, "querysource.queries.qs.QS"),
    ],
)
async def test_failure_is_tracked_and_notified(job, target):
    run = ticket()
    writer = SimpleNamespace(finish=Mock())
    notifications = SimpleNamespace(notify=Mock())
    query = SimpleNamespace(query=AsyncMock(side_effect=RuntimeError("failed")))
    with patch(target, return_value=query):
        await job("foo", notifications, job_id="query_foo", guard=AsyncMock(return_value=run), writer=writer)
    assert writer.finish.call_args.kwargs["status"] == "failed"
    writer.finish.assert_called_once()
    notifications.notify.assert_called_once()


@pytest.mark.parametrize(
    "job_id,kind", [("qsj2-multi-abc-foo", "multi"), ("cache_foo", "cache"), ("query_foo", "query")]
)
def test_kind(job_id, kind):
    """Both legacy and qualified IDs preserve their job kind."""
    assert _kind_of(job_id) == kind


async def test_slot_failure_is_open(setup_scheduler):
    """A trigger the slot walk cannot evaluate must not block the job."""
    scheduler = setup_scheduler
    with patch("querysource.scheduler.scheduler.scheduled_slot", side_effect=ValueError("bad trigger")):
        assert await scheduler.admit(None, "foo", "query_foo") is True
    scheduler._history.claim.assert_not_awaited()


@pytest.mark.parametrize(
    "job,target",
    [(scheduled_query_job, "querysource.queries.qs.QS"), (cache_refresh_job, "querysource.queries.qs.QS")],
)
async def test_returned_error_is_a_failure(job, target):
    """QS.query() reports SQL errors in its return value, without raising."""
    writer = SimpleNamespace(finish=Mock())
    notifications = SimpleNamespace(notify=Mock())
    query = SimpleNamespace(query=AsyncMock(return_value=[None, "Postgres Error: conflict with recovery"]))
    with patch(target, return_value=query):
        await job("foo", notifications, job_id="query_foo", guard=AsyncMock(return_value=ticket()), writer=writer)

    assert writer.finish.call_args.kwargs["status"] == "failed"
    assert "conflict with recovery" in writer.finish.call_args.kwargs["error"]
    notifications.notify.assert_called_once()


async def test_last_occurrence_is_still_claimed(setup_scheduler):
    """APScheduler removes a finishing job before its last run executes."""
    scheduler = setup_scheduler
    run = ticket()
    scheduler._registered_jobs = {"query_foo": SimpleNamespace(trigger=Mock(), kwargs={})}
    scheduler._scheduler.get_job.return_value = None
    scheduler._history.claim.return_value = run
    with patch("querysource.scheduler.scheduler.scheduled_slot", return_value=run.scheduled_for):
        assert await scheduler.admit(None, "foo", "query_foo") is run
