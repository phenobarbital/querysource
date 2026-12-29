"""Tests for the fire-and-forget scheduler history writer."""

import asyncio
from datetime import datetime, timezone

import pytest

from querysource.scheduler.history import HistoryWriter, RunTicket, tracked_run


TICKET = RunTicket(
    run_id="run-1",
    job_id="job-1",
    slug="daily",
    kind="query",
    scheduled_for=datetime(2026, 12, 29, tzinfo=timezone.utc),
    trigger="scheduled",
    started_at=datetime(2026, 12, 29, tzinfo=timezone.utc),
)


class StubHistory:
    """History apply surface used by the writer tests."""

    read_timeout = 0.05

    def __init__(self, *, delay: float = 0, error: Exception | None = None) -> None:
        self.delay = delay
        self.error = error
        self.events: list[tuple[str, dict]] = []

    async def _apply_finish(self, **payload: object) -> None:
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        self.events.append(("finish", payload))


@pytest.mark.asyncio
async def test_writer_never_blocks() -> None:
    history = StubHistory(delay=10)
    writer = HistoryWriter(history)
    writer.start()

    started = asyncio.get_running_loop().time()
    writer.finish(TICKET, status="success", error=None, details={})
    elapsed = asyncio.get_running_loop().time() - started

    assert elapsed < 0.01
    await writer.drain(0.01)


@pytest.mark.asyncio
async def test_writer_errors_swallowed(caplog: pytest.LogCaptureFixture) -> None:
    history = StubHistory(error=RuntimeError("store down"))
    writer = HistoryWriter(history)
    writer.start()
    writer.finish(TICKET, status="success", error=None, details={})

    await asyncio.wait_for(writer._queue.join(), 0.2)
    assert "store down" in caplog.text
    await writer.drain()


@pytest.mark.asyncio
async def test_queue_full_drops(caplog: pytest.LogCaptureFixture) -> None:
    writer = HistoryWriter(StubHistory(), maxsize=1)

    writer.finish(TICKET, status="success", error=None, details={})
    writer.finish(TICKET, status="success", error=None, details={})
    writer.finish(TICKET, status="success", error=None, details={})

    assert writer.dropped == 2
    assert "dropped 1 history events" in caplog.text


@pytest.mark.asyncio
async def test_tracked_run_success_and_failure() -> None:
    history = StubHistory()
    writer = HistoryWriter(history)
    writer.start()

    async with tracked_run(TICKET, writer):
        pass
    with pytest.raises(ValueError, match="bad"):
        async with tracked_run(TICKET, writer):
            raise ValueError("bad")

    await asyncio.wait_for(writer._queue.join(), 0.2)
    assert [payload["status"] for _, payload in history.events] == ["success", "failed"]
    await writer.drain()


@pytest.mark.asyncio
async def test_tracked_run_noop_for_bool() -> None:
    history = StubHistory()
    writer = HistoryWriter(history)

    async with tracked_run(True, writer):
        pass

    assert writer._queue.empty()


@pytest.mark.asyncio
async def test_drain_timeout() -> None:
    writer = HistoryWriter(StubHistory(delay=10))
    writer.start()
    writer.finish(TICKET, status="success", error=None, details={})

    started = asyncio.get_running_loop().time()
    await writer.drain(0.1)
    elapsed = asyncio.get_running_loop().time() - started

    assert elapsed < 0.2
