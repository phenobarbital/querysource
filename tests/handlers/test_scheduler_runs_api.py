"""Scheduler history HTTP behavior with an in-memory scheduler stub."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from querysource.handlers.scheduler import SchedulerJobsView, SchedulerRunNowView, SchedulerRunsView
from querysource.scheduler.history import HistoryUnavailable
from querysource.scheduler.scheduler import RunInProgress


@pytest.fixture
async def api():
    """Provide a client and configurable history and scheduler."""
    job = SimpleNamespace(id="query_test", name="test", kwargs={"slug": "test"}, next_run_time=None, trigger="interval")
    aps = SimpleNamespace(get_job=lambda key: job if key == job.id else None, get_jobs=lambda: [job], running=True)
    history = SimpleNamespace(
        last_runs=AsyncMock(return_value={}),
        list_runs=AsyncMock(return_value=([], 0)),
        get_run=AsyncMock(return_value=None),
    )
    scheduler = SimpleNamespace(
        _scheduler=aps,
        _timezone="UTC",
        _history=history,
        run_now=AsyncMock(return_value=SimpleNamespace(run_id="r1")),
        set_job_paused_durable=AsyncMock(return_value=True),
    )
    app = web.Application()
    app["qs_scheduler"] = scheduler
    app.router.add_view("/jobs", SchedulerJobsView)
    app.router.add_view("/jobs/{job_id}", SchedulerJobsView)
    app.router.add_view("/jobs/{job_id}/run", SchedulerRunNowView)
    app.router.add_view("/jobs/{job_id}/runs", SchedulerRunsView)
    app.router.add_view("/runs", SchedulerRunsView)
    app.router.add_view("/runs/{run_id}", SchedulerRunsView)
    client = TestClient(TestServer(app))
    await client.start_server()
    yield client, scheduler
    await client.close()


async def test_overlay_and_degraded(api):
    """Jobs remain visible when history is unavailable."""
    client, scheduler = api
    scheduler._history.last_runs.return_value = {"query_test": {"run_id": "r1", "status": "success"}}
    body = await (await client.get("/jobs")).json()
    assert body["history_available"] and body["jobs"][0]["paused"]
    assert body["jobs"][0]["last_run"]["run_id"] == "r1"
    scheduler._history.last_runs.side_effect = HistoryUnavailable("down")
    body = await (await client.get("/jobs")).json()
    assert not body["history_available"] and body["jobs"][0]["last_run"] is None


async def test_history_filters_and_errors(api):
    """History filters are bounded and unavailable reads return 503."""
    client, scheduler = api
    response = await client.get("/jobs/query_test/runs?limit=500&offset=2&status=failed&since=2026-01-01T00:00:00Z")
    assert response.status == 200
    assert (await response.json())["limit"] == 200
    assert scheduler._history.list_runs.await_args.kwargs["job_id"] == "query_test"
    assert scheduler._history.list_runs.await_args.kwargs["status"] == "failed"
    assert (await client.get("/runs/missing")).status == 404
    scheduler._history.list_runs.side_effect = HistoryUnavailable("down")
    assert (await client.get("/runs")).status == 503
    assert (await client.get("/runs?limit=bad")).status == 400


async def test_manual_run_and_pause(api):
    """Manual run errors and durable pause are mapped to HTTP responses."""
    client, scheduler = api
    assert (await client.post("/jobs/missing/run")).status == 404
    response = await client.post("/jobs/query_test/run")
    assert response.status == 202 and (await response.json())["run_id"] == "r1"
    scheduler.run_now.side_effect = RunInProgress("old")
    response = await client.post("/jobs/query_test/run")
    assert response.status == 409 and (await response.json())["run_id"] == "old"
    scheduler.run_now.side_effect = RuntimeError("down")
    assert (await client.post("/jobs/query_test/run")).status == 503
    response = await client.patch("/jobs/query_test", json={"action": "pause", "reason": "test"})
    assert response.status == 200
    scheduler.set_job_paused_durable.assert_awaited_once_with("query_test", True, user=None, reason="test")


async def test_manual_multi_grant(api, monkeypatch):
    """Manual multi runs reuse the scheduler grant gate."""
    client, scheduler = api
    job = scheduler._scheduler.get_job("query_test")
    job.id = "multi_test"

    async def deny(self, slug, tenant):
        raise web.HTTPForbidden()

    monkeypatch.setattr(SchedulerJobsView, "_enforce_scheduler_grant", deny)
    assert (await client.post("/jobs/multi_test/run")).status == 403
    scheduler.run_now.assert_not_awaited()


async def test_paused_comes_from_the_definition(api):
    """A job that still fires locally is reported paused when its definition is."""
    client, scheduler = api
    job = scheduler._scheduler.get_job("query_test")
    job.next_run_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    scheduler.paused_job_ids = AsyncMock(return_value={"query_test"})
    for path in ("/jobs", "/jobs/query_test"):
        body = await (await client.get(path)).json()
        item = body["jobs"][0] if "jobs" in body else body
        assert item["paused"] is True and item["next_run_time"] is None
