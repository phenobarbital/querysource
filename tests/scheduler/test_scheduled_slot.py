"""Tests for deterministic scheduler slots and interval anchors."""

from datetime import datetime, timedelta, timezone

import pytest
from apscheduler.triggers.interval import IntervalTrigger

from querysource.conf import QS_SCHEDULER_INTERVAL_ANCHOR
from querysource.scheduler.history import occurrence_id, scheduled_slot
from querysource.scheduler.scheduler import QSScheduler


@pytest.fixture
def scheduler():
    """Build a scheduler without starting APScheduler or opening a database."""
    return QSScheduler(loop=None)


@pytest.mark.parametrize(
    ("schedule_type", "schedule"),
    [
        ("cron", {"minute": "*/1", "timezone": "UTC"}),
        ("crontab", {"crontab": "*/1 * * * *", "timezone": "UTC"}),
        ("interval", {"minutes": 5, "timezone": "UTC"}),
        ("hourly", {"minute": 15, "timezone": "UTC"}),
        ("daily", {"hour": 6, "minute": 0, "timezone": "UTC"}),
        ("weekly", {"day_of_week": "mon", "hour": 6, "minute": 0, "timezone": "UTC"}),
        ("monthly", {"day": 1, "hour": 6, "minute": 0, "timezone": "UTC"}),
        (
            "biweekly",
            {
                "day_of_week": "mon",
                "hour": 6,
                "minute": 0,
                "start_date": "2026-01-05",
                "timezone": "UTC",
            },
        ),
    ],
)
def test_workers_share_latest_slot_for_each_schedule_type(scheduler, schedule_type, schedule):
    now = datetime(2026, 6, 15, 6, 14, 30, tzinfo=timezone.utc)
    trigger = scheduler._parse_trigger(schedule_type, schedule)

    first = scheduled_slot(trigger, now, lookback=timedelta(days=370))
    second = scheduled_slot(trigger, now + timedelta(seconds=3), lookback=timedelta(days=370))

    assert first == second
    assert first <= now
    assert first.tzinfo is not None


def test_minute_cron_returns_latest_minute(scheduler):
    now = datetime(2026, 6, 15, 6, 14, 30, 400000, tzinfo=timezone.utc)
    trigger = scheduler._parse_trigger("cron", {"minute": "*/1", "timezone": "UTC"})

    assert scheduled_slot(trigger, now, lookback=timedelta(days=1)) == datetime(2026, 6, 15, 6, 14, tzinfo=timezone.utc)


def test_daily_slot_at_fire_time_and_after(scheduler):
    trigger = scheduler._parse_trigger("daily", {"hour": 6, "minute": 0, "timezone": "America/New_York"})
    fire_time = datetime(2026, 6, 15, 6, 0, 0, 400000, tzinfo=timezone(timedelta(hours=-4)))
    after = datetime(2026, 6, 15, 6, 14, tzinfo=timezone(timedelta(hours=-4)))

    expected = datetime(2026, 6, 15, 6, 0, tzinfo=timezone(timedelta(hours=-4)))
    assert scheduled_slot(trigger, fire_time, lookback=timedelta(days=2)) == expected
    assert scheduled_slot(trigger, after, lookback=timedelta(days=2)) == expected


def test_interval_without_start_date_uses_fixed_anchor(scheduler):
    trigger = scheduler._parse_trigger("interval", {"hours": 1})

    assert isinstance(trigger, IntervalTrigger)
    assert trigger.start_date.replace(tzinfo=None) == datetime.fromisoformat(QS_SCHEDULER_INTERVAL_ANCHOR)


def test_interval_explicit_start_date_is_untouched(scheduler):
    start_date = "2026-06-01T04:30:00+00:00"
    trigger = scheduler._parse_trigger("interval", {"hours": 1, "start_date": start_date})

    assert isinstance(trigger, IntervalTrigger)
    assert trigger.start_date == datetime.fromisoformat(start_date)


def test_scheduled_slot_falls_back_to_second(scheduler):
    trigger = scheduler._parse_trigger("daily", {"hour": 6, "minute": 0, "timezone": "UTC"})
    now = datetime(2026, 6, 15, 6, 14, 30, 123456, tzinfo=timezone.utc)

    assert scheduled_slot(trigger, now, lookback=timedelta(seconds=1)) == now.replace(microsecond=0)


def test_occurrence_id_uses_utc_iso8601():
    slot = datetime(2026, 6, 15, 6, 0, tzinfo=timezone(timedelta(hours=-4)))

    assert occurrence_id("query_daily", slot) == "query_daily|2026-06-15T10:00:00+00:00"


def test_interval_anchor_uses_scheduler_timezone(scheduler):
    """The anchor must not depend on the host's local timezone."""
    scheduler._timezone = "Asia/Kolkata"

    trigger = scheduler._parse_trigger("interval", {"hours": 1})

    assert str(trigger.timezone) == "Asia/Kolkata"


@pytest.mark.parametrize("kind", ["cron", "interval"])
def test_jitter_does_not_change_the_slot(scheduler, kind):
    schedule = {"cron": {"minute": "*/5"}, "interval": {"minutes": 5}}[kind]
    trigger = scheduler._parse_trigger(kind, {**schedule, "jitter": 60, "timezone": "UTC"})
    now = datetime(2026, 6, 15, 6, 14, 30, tzinfo=timezone.utc)

    slots = {scheduled_slot(trigger, now, lookback=timedelta(days=1)) for _ in range(5)}

    assert slots == {datetime(2026, 6, 15, 6, 10, tzinfo=timezone.utc)}
    assert trigger.jitter == 60


@pytest.mark.parametrize("hour,expected", [("*", (6, 14, 30)), ("1-4", (4, 59, 59))])
def test_dense_schedule_slot(scheduler, hour, expected):
    trigger = scheduler._parse_trigger("cron", {"hour": hour, "minute": "*", "second": "*", "timezone": "UTC"})
    now = datetime(2026, 6, 15, 6, 14, 30, tzinfo=timezone.utc) if hour == "*" else datetime(
        2026, 6, 15, 9, 0, tzinfo=timezone.utc
    )

    assert scheduled_slot(trigger, now, lookback=timedelta(days=1)) == now.replace(
        hour=expected[0], minute=expected[1], second=expected[2]
    )
