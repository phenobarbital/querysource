"""Exact qsurl capability declarations per provider (spec §3 Module 5, AC9)."""
from __future__ import annotations

import pytest

from querysource.models import QueryObject
from querysource.providers.abstract import BaseProvider
from querysource.providers.bigquery import bigqueryProvider
from querysource.providers.cassandra import cassandraProvider
from querysource.providers.mysql import mysqlProvider
from querysource.providers.pg import pgProvider
from querysource.providers.sql import sqlProvider
from querysource.providers.sqlserver import sqlserverProvider
from querysource.qsurl import capabilities as caps


@pytest.mark.parametrize("provider", [pgProvider, bigqueryProvider])
@pytest.mark.parametrize("render_method", ["filter_conditions", "_filter_conditions_cy"])
async def test_parser_renders_both_range_bounds(provider: type[BaseProvider], render_method: str) -> None:
    """Render both date bounds through the provider's default and Cython filter methods."""
    query = "SELECT * FROM t {where_cond}"
    parser = provider.__parser__(definition=None, conditions=QueryObject(query_raw=query), query=query)
    parser.cond_definition = {}
    parser.filter = {"created_at": {">=": "2025-01-01", "<": "2025-02-01"}}

    rendered = await getattr(parser, render_method)(query)

    _, _, predicate = rendered.partition(" WHERE ")
    assert predicate.strip().replace('"', "'") == "(created_at >= '2025-01-01' AND created_at < '2025-02-01')"


@pytest.mark.parametrize(
    "cls,expected,scan",
    [
        (BaseProvider, {"select", "filter", "in_list", "null_check"}, True),
        (
            sqlProvider,
            {"select", "filter", "in_list", "null_check", "alias", "sort", "limit", "offset"},
            True,
        ),
        (
            pgProvider,
            {
                "select",
                "filter",
                "in_list",
                "null_check",
                "alias",
                "sort",
                "limit",
                "offset",
                "text_match",
                "range",
            },
            True,
        ),
        (cassandraProvider, {"select", "filter", "in_list", "null_check", "limit"}, False),
        (mysqlProvider, {"select", "filter", "in_list", "null_check", "text_match"}, True),
        (sqlserverProvider, {"select", "filter", "in_list", "null_check", "text_match"}, True),
        (
            bigqueryProvider,
            {"select", "filter", "in_list", "null_check", "alias", "sort", "limit", "offset", "text_match", "range"},
            True,
        ),
    ],
)
def test_capability_sets(cls, expected, scan):
    assert cls.capabilities == frozenset(expected)
    assert isinstance(cls.capabilities, frozenset)
    assert cls.residual_scan is scan
    assert caps.validate(cls.capabilities) == cls.capabilities


def test_no_provider_declares_phase1_unsupported():
    for cls in (BaseProvider, sqlProvider, pgProvider, cassandraProvider):
        assert not (cls.capabilities & caps.UNSUPPORTED_PHASE1)
