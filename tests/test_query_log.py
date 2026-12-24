"""Tests for the ad-hoc query log helper (FEAT-186)."""
import logging

from querysource.queries.query_log import log_raw_query


def test_log_raw_query_format(caplog):
    logger = logging.getLogger("tests.query_log")
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        log_raw_query(logger, "queries/run", "SELECT 1\nFROM t", driver="pg", parameters={"b": "s3cret", "a": 1})
    (record,) = [r for r in caplog.records if r.name == logger.name]
    assert record.levelno == logging.DEBUG
    assert record.getMessage() == (
        "queries/run driver=pg datasource=None parameters=['a', 'b'] query='SELECT 1\\nFROM t'"
    )


def test_log_raw_query_without_parameters(caplog):
    logger = logging.getLogger("tests.query_log")
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        log_raw_query(logger, "test/queries", {"find": "t"}, datasource="main")
    (record,) = [r for r in caplog.records if r.name == logger.name]
    assert record.getMessage() == "test/queries driver=None datasource=main parameters=[] query={'find': 't'}"
