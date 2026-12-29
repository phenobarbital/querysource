"""Notification Callbacks for QSScheduler.

Pluggable callback registry for scheduler job error notifications.
v1 ships with a logging-only callback; future versions may add
Telegram, Slack, or webhook callbacks.
"""
import asyncio
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from navconfig.logging import logging

from querysource.conf import (
    ENVIRONMENT,
    EVENT_CHAT_BOT,
    EVENT_CHAT_ID,
    QS_SCHEDULER_ALERT_COOLDOWN,
    QS_SCHEDULER_ALERT_EMAILS,
    QS_SCHEDULER_ALERT_SLACK_CHANNEL,
    QS_SCHEDULER_ALERT_URL,
    QS_SCHEDULER_NOTIFY,
)

logger = logging.getLogger("QSScheduler.Notifications")


def logging_callback(job_id: str, slug: str, error: Exception) -> None:
    """Default notification callback — logs at WARNING level."""
    logger.warning(
        f"Scheduler job {job_id} (slug={slug}) failed: {error}"
    )


class AlertCallback:
    """async-notify failure alerts; sync entry point, async send, never raises."""

    def __init__(
        self,
        provider: str = QS_SCHEDULER_NOTIFY,
        *,
        per_job: Mapping[str, str] | None = None,
        environment: str = ENVIRONMENT,
        link: str | None = QS_SCHEDULER_ALERT_URL,
    ) -> None:
        """Configure the default provider, per-job overrides and message context."""
        self.provider = (provider or "none").lower()
        self.per_job: dict[str, str] = dict(per_job or {})
        self.environment = environment
        self.link = link
        self._last_warning: float = 0.0
        # The loop only holds weak references to tasks; keep sends alive until done.
        self._pending: set[asyncio.Task] = set()

    def __call__(self, job_id: str, slug: str, error: Exception) -> None:
        """Schedule a failure alert for job_id; never raises."""
        try:
            # Untracked runs have no scheduled time: report when the failure was seen.
            failed_at = getattr(error, "scheduled_for", None) or datetime.now(timezone.utc)
            message = (
                f"🛑 [{self.environment} QSScheduler] {slug} ({job_id}) failed at "
                f"{failed_at.isoformat(timespec='seconds')}: {str(error)[:500]}"
            )
            self._schedule(self.per_job.get(job_id, self.provider), message)
        except Exception:
            logger.exception("Unable to schedule scheduler failure alert")

    def warn_history_unavailable(self, job_id: str, slug: str) -> None:
        """Schedule a rate-limited alert when a run could not be tracked."""
        try:
            now = time.monotonic()
            if self._last_warning and now - self._last_warning < QS_SCHEDULER_ALERT_COOLDOWN:
                return
            self._last_warning = now
            message = f"⚠️ [{self.environment} QSScheduler] {slug} ({job_id}) history unavailable, ran untracked"
            self._schedule(self.per_job.get(job_id, self.provider), message)
        except Exception:
            logger.exception("Unable to schedule scheduler history warning")

    def _schedule(self, provider: str, message: str) -> None:
        """Schedule an async alert send when a provider is enabled."""
        provider = (provider or "none").lower()
        if provider == "none":
            return
        if self.link:
            message = f"{message}\n{self.link}"
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._send(provider, message))
            self._pending.add(task)
            task.add_done_callback(self._pending.discard)
        except RuntimeError:
            logger.warning("Cannot schedule scheduler alert without a running event loop")

    async def _send(self, provider: str, message: str) -> None:
        """Send an alert through async-notify, swallowing integration failures."""
        senders = {"telegram": self._send_telegram, "email": self._send_email, "slack": self._send_slack}
        sender = senders.get(provider)
        if sender is None:
            logger.warning("Unknown scheduler alert provider %s", provider)
            return
        try:
            await sender(message)
        except Exception:
            logger.exception("Scheduler alert send failed")

    async def _send_telegram(self, message: str) -> None:
        """Send the alert to the configured Telegram chat."""
        if not EVENT_CHAT_BOT or not EVENT_CHAT_ID:
            logger.warning("Scheduler Telegram alert credentials are not configured")
            return
        from notify import Notify
        from notify.models import Chat

        chat = Chat(chat_id=EVENT_CHAT_ID, chat_name="Navigator")
        async with Notify("telegram", bot_token=EVENT_CHAT_BOT) as conn:
            await conn.send(recipient=[chat], message=message)

    async def _send_email(self, message: str) -> None:
        """Email the alert to QS_SCHEDULER_ALERT_EMAILS (SMTP settings come from async-notify)."""
        addresses = [item.strip() for item in (QS_SCHEDULER_ALERT_EMAILS or "").split(",") if item.strip()]
        if not addresses:
            logger.warning("Scheduler email alert recipients are not configured")
            return
        from notify import Notify
        from notify.models import Account, Actor

        recipients = [Actor(name=item, account=Account(provider="email", address=item)) for item in addresses]
        # The email provider connects inside send(), so only close() is ours.
        mailer = Notify("email")
        try:
            await mailer.send(recipient=recipients, message=message, subject=message.splitlines()[0][:150])
        finally:
            await mailer.close()

    async def _send_slack(self, message: str) -> None:
        """Post the alert to the configured Slack channel."""
        if not QS_SCHEDULER_ALERT_SLACK_CHANNEL:
            logger.warning("Scheduler Slack alert channel is not configured")
            return
        from notify import Notify
        from notify.models import Channel

        channel = Channel(channel_id=QS_SCHEDULER_ALERT_SLACK_CHANNEL, channel_name="alerts")
        async with Notify("slack") as conn:
            await conn.send(recipient=[channel], message=message)


class NotificationManager:
    """Pluggable callback registry for scheduler job notifications."""

    def __init__(self):
        self._callbacks: list[Callable] = []
        # Register default logging callback
        self.add_callback(logging_callback)

    def add_callback(self, callback: Callable) -> None:
        """Register a notification callback.

        Args:
            callback: Callable with signature (job_id, slug, error) -> None.
        """
        self._callbacks.append(callback)

    def notify(self, job_id: str, slug: str, error: Exception) -> None:
        """Invoke all registered callbacks.

        Each callback is called independently; a failing callback
        does not prevent subsequent callbacks from running.

        Args:
            job_id: The scheduler job identifier.
            slug: The query slug associated with the job.
            error: The exception that triggered the notification.
        """
        for callback in self._callbacks:
            try:
                callback(job_id=job_id, slug=slug, error=error)
            except Exception as exc:
                logger.error(f"Notification callback failed: {exc}")
