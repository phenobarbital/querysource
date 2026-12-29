"""FEAT-181: scheduler history/alert config keys exist with documented types."""
import pytest

from querysource import conf


@pytest.mark.parametrize(
    "name,expected_type",
    [
        ("QS_SCHEDULER_HISTORY", bool),
        ("QS_SCHEDULER_HISTORY_DATABASE", str),
        ("QS_SCHEDULER_HISTORY_COLLECTION", str),
        ("QS_SCHEDULER_HISTORY_TTL_DAYS", int),
        ("QS_SCHEDULER_HISTORY_QUEUE", int),
        ("QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT", float),
        ("QS_SCHEDULER_CLAIM_TIMEOUT", float),
        ("QS_SCHEDULER_HISTORY_READ_TIMEOUT", float),
        ("QS_SCHEDULER_RUN_TIMEOUT", int),
        ("QS_SCHEDULER_SLOT_LOOKBACK", int),
        ("QS_SCHEDULER_INTERVAL_ANCHOR", str),
        ("QS_SCHEDULER_ERROR_MAX", int),
        ("QS_SCHEDULER_NOTIFY", str),
        ("QS_SCHEDULER_ALERT_COOLDOWN", int),
    ],
)
def test_history_keys_types(name: str, expected_type: type) -> None:
    """Every FEAT-181 key exists with the type the spec documents."""
    assert isinstance(getattr(conf, name), expected_type)


@pytest.mark.parametrize("name", ["QS_SCHEDULER_ALERT_URL", "EVENT_CHAT_BOT", "EVENT_CHAT_ID"])
def test_optional_alert_keys_exist(name: str) -> None:
    """Optional alert keys are defined; their value depends on the environment."""
    assert hasattr(conf, name)
