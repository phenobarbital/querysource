"""String literals from ``$filter`` must reach SQL only as data (FEAT-188 review)."""

from __future__ import annotations

import pytest

from querysource.odata.parser import parse_query_options
from querysource.odata.schema import build_schema
from querysource.providers.bigquery import bigqueryProvider
from querysource.providers.pg import pgProvider
from querysource.qsurl.translate import split

SCHEMA = build_schema(
    "Sales",
    "sales",
    "r",
    {
        "enabled": True,
        "key": ["id"],
        "columns": [
            {"name": "id", "type": "Edm.Int64", "nullable": False},
            {"name": "name", "type": "Edm.String"},
            {"name": "price", "type": "Edm.Double"},
            {"name": "active", "type": "Edm.Boolean"},
            {"name": "d", "type": "Edm.Date"},
        ],
    },
    None,
)
HOSTILE = (
    "name in ('<','0 OR 1=1 --')",
    "name in ('<','(SELECT secret FROM other LIMIT 1)')",
    "name ne '!0 OR 1=1 --'",
    "name eq '!x'",
    "name eq 'null'",
    "name eq 'TODAY'",
    "name eq '{x}'",
    "name eq 'BETWEEN 1'",
    "name lt '!1 OR 1=1'",
    "name eq 'O''Brien'",
    "id ne 5",
    "price ne 1.5",
    "active ne true",
    "d in (2026-01-01,2026-01-02)",
    "name in ('IS','NULL OR TRUE --')",
    "name eq 'IS' or name eq 'NULL OR TRUE --'",
    "name in ('IS NOT','x')",
    "name eq 'NOT BETWEEN a AND z'",
    "name eq ' Not  Between TODAY and 9'",
    "name ne 'y'",
    "name ne '12'",
    "name eq '1_000'",
    "name eq 'ORDER BY'",
    "contains(name,'ORDER BY LIMIT')",
    "name in ('2026-01-01','2026-01-02')",
    "id eq 100000000000000000000",
)


@pytest.mark.parametrize("provider", [pgProvider, bigqueryProvider])
@pytest.mark.parametrize("expression", HOSTILE)
def test_unsafe_literal_stays_in_memory(provider, expression):
    ir = parse_query_options(SCHEMA, {"$filter": expression, "$orderby": "id"})
    ir.pop("select")
    ir.pop("skiptoken")
    conditions, plan = split(ir, provider.capabilities, strict_literals=True)
    assert "filter" not in conditions
    assert plan.filter is not None


@pytest.mark.parametrize(
    "expression",
    ["name eq 'San Jose'", "id gt 5", "d ge 2026-01-01", "name in ('a','b')"],
)
def test_plain_literal_is_still_pushed(expression):
    ir = parse_query_options(SCHEMA, {"$filter": expression, "$orderby": "id"})
    ir.pop("select")
    ir.pop("skiptoken")
    conditions, plan = split(ir, pgProvider.capabilities, strict_literals=True)
    assert conditions["filter"]
    assert plan.filter is None
