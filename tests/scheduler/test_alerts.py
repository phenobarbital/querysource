"""Tests for scheduler failure alerts."""

import asyncio
import sys
import types
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from querysource.scheduler import notifications
from querysource.scheduler.history import RunTicket, tracked_run
from querysource.scheduler.notifications import AlertCallback


class FakeConnection:
    """Capture messages sent by the fake async-notify client."""

    def __init__(self, sent: list[dict[str, object]]) -> None:
        self.sent = sent

    async def __aenter__(self) -> "FakeConnection":
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None

    async def send(self, *, recipient: list[object], message: str) -> None:
        self.sent.append({"recipient": recipient, "message": message})


class FakeNotify:
    """Fake async-notify provider used by the callback tests."""

    instances: list["FakeNotify"] = []

    def __init__(self, provider: str, **kwargs: object) -> None:
        self.provider = provider
        self.kwargs = kwargs
        self.sent: list[dict[str, object]] = []
        self.connection = FakeConnection(self.sent)
        self.instances.append(self)

    async def send(self, **kwargs: object) -> None:
        self.sent.append(kwargs)

    async def close(self) -> None:
        self.closed = True

    def __await__(self):
        return self.connection.__await__()

    async def __aenter__(self) -> FakeConnection:
        return self.connection

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


@pytest.fixture
def fake_notify(monkeypatch: pytest.MonkeyPatch) -> list[FakeNotify]:
    """Install fake notify and Telegram Chat modules."""
    FakeNotify.instances = []
    chat_module = types.ModuleType("notify.models")

    class Chat:
        def __init__(self, *, chat_id: str, chat_name: str) -> None:
            self.chat_id = chat_id
            self.chat_name = chat_name

    class Account:
        def __init__(self, *, provider: str, address: str) -> None:
            self.provider = provider
            self.address = address

    class Actor:
        def __init__(self, *, name: str, account: Account) -> None:
            self.name = name
            self.account = account

    class Channel:
        def __init__(self, *, channel_id: str, channel_name: str) -> None:
            self.channel_id = channel_id
            self.channel_name = channel_name

    chat_module.Chat = Chat
    chat_module.Account = Account
    chat_module.Actor = Actor
    chat_module.Channel = Channel
    notify_module = types.ModuleType("notify")
    notify_module.Notify = FakeNotify
    monkeypatch.setitem(sys.modules, "notify", notify_module)
    monkeypatch.setitem(sys.modules, "notify.models", chat_module)
    monkeypatch.setattr(notifications, "EVENT_CHAT_BOT", "bot-token")
    monkeypatch.setattr(notifications, "EVENT_CHAT_ID", "chat-id")
    return FakeNotify.instances


async def drain_tasks() -> None:
    """Allow callback-created tasks to complete."""
    await asyncio.sleep(0)
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_alert_callback_sends_telegram_failure(fake_notify: list[FakeNotify]) -> None:
    """A failure callback schedules one Telegram message with the error text."""
    callback = notifications.AlertCallback(provider="telegram", environment="test")

    callback("job-1", "daily", RuntimeError("database is down"))
    await drain_tasks()

    assert len(fake_notify) == 1
    assert fake_notify[0].provider == "telegram"
    assert fake_notify[0].kwargs == {"bot_token": "bot-token"}
    message = fake_notify[0].sent[0]["message"]
    assert "[test QSScheduler] daily (job-1) failed at " in message
    assert message.split("\n")[0].endswith(": database is down")


@pytest.mark.asyncio
async def test_per_job_override_wins_and_none_disables(fake_notify: list[FakeNotify]) -> None:
    """Per-job provider selection wins, while none schedules no send."""
    callback = notifications.AlertCallback(provider="none", per_job={"job-1": "telegram"})

    callback("job-1", "daily", RuntimeError("failure"))
    callback("job-2", "hourly", RuntimeError("failure"))
    await drain_tasks()

    assert len(fake_notify) == 1
    assert fake_notify[0].provider == "telegram"


@pytest.mark.asyncio
async def test_history_warning_is_rate_limited(fake_notify: list[FakeNotify], monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated history warnings are limited to one per cooldown."""
    clock = iter((100.0, 101.0, 701.0))
    monkeypatch.setattr(notifications.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(notifications, "QS_SCHEDULER_ALERT_COOLDOWN", 600)
    callback = notifications.AlertCallback(provider="telegram")

    callback.warn_history_unavailable("job-1", "daily")
    callback.warn_history_unavailable("job-1", "daily")
    await drain_tasks()
    callback.warn_history_unavailable("job-1", "daily")
    await drain_tasks()

    assert len(fake_notify) == 2
    assert "history unavailable, ran untracked" in fake_notify[0].sent[0]["message"]


def test_callback_without_running_loop_does_not_raise() -> None:
    """The synchronous callback swallows the missing-loop RuntimeError."""
    notifications.AlertCallback(provider="telegram")("job-1", "daily", RuntimeError("failure"))


@pytest.mark.asyncio
async def test_pending_send_is_referenced_until_done(fake_notify: list[FakeNotify]) -> None:
    """The callback keeps a strong reference to the send task, then releases it."""
    callback = notifications.AlertCallback(provider="telegram")

    callback("job-1", "daily", RuntimeError("failure"))
    assert len(callback._pending) == 1

    await drain_tasks()
    assert not callback._pending


@pytest.mark.asyncio
async def test_email_alert_goes_to_configured_addresses(
    fake_notify: list[FakeNotify], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The email provider sends to every configured address and closes."""
    monkeypatch.setattr(notifications, "QS_SCHEDULER_ALERT_EMAILS", "a@example.com, b@example.com")

    notifications.AlertCallback(provider="email")("job-1", "daily", RuntimeError("failure"))
    await drain_tasks()

    sent = fake_notify[0].sent[0]
    assert fake_notify[0].provider == "email"
    assert [actor.account.address for actor in sent["recipient"]] == ["a@example.com", "b@example.com"]
    assert "daily (job-1) failed" in sent["subject"]
    assert fake_notify[0].closed


@pytest.mark.asyncio
async def test_slack_alert_goes_to_configured_channel(
    fake_notify: list[FakeNotify], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The slack provider posts to the configured channel."""
    monkeypatch.setattr(notifications, "QS_SCHEDULER_ALERT_SLACK_CHANNEL", "C123")

    notifications.AlertCallback(provider="slack")("job-1", "daily", RuntimeError("failure"))
    await drain_tasks()

    sent = fake_notify[0].connection.sent[0]
    assert fake_notify[0].provider == "slack"
    assert sent["recipient"][0].channel_id == "C123"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,setting",
    [("email", "QS_SCHEDULER_ALERT_EMAILS"), ("slack", "QS_SCHEDULER_ALERT_SLACK_CHANNEL")],
)
async def test_missing_recipient_sends_nothing(
    fake_notify: list[FakeNotify], monkeypatch: pytest.MonkeyPatch, provider: str, setting: str
) -> None:
    """Without a recipient no provider is built."""
    monkeypatch.setattr(notifications, setting, None)

    notifications.AlertCallback(provider=provider)("job-1", "daily", RuntimeError("failure"))
    await drain_tasks()

    assert not fake_notify


async def test_alert_names_the_scheduled_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tracked run's failure reports when the occurrence was due."""
    alerts = AlertCallback("telegram", environment="test", link=None)
    sent: list[str] = []
    monkeypatch.setattr(alerts, "_schedule", lambda provider, message: sent.append(message))
    due = datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc)
    ticket = RunTicket("run", "job-1", "daily", "query", due, "scheduled", due)

    with pytest.raises(RuntimeError) as error:
        async with tracked_run(ticket, MagicMock()):
            raise RuntimeError("boom")
    alerts("job-1", "daily", error.value)

    assert sent == ["🛑 [test QSScheduler] daily (job-1) failed at 2026-10-20T10:00:00+00:00: boom"]
