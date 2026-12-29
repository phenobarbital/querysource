"""FEAT-181: QSSCHEDULER.md documents run history."""

from pathlib import Path


def test_history_section_present() -> None:
    text = (Path(__file__).parents[2] / "docs" / "QSSCHEDULER.md").read_text(encoding="utf-8")
    assert "## Run history (FEAT-181)" in text
    assert "QS_SCHEDULER_HISTORY_TTL_DAYS" in text
