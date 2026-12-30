"""FEAT-191: the saved filter of a query always applies."""
from __future__ import annotations

import logging
import sys
import types

import pytest

try:
    import navconfig.logging  # noqa: F401
except Exception:
    logging.Logger.notice = logging.Logger.info
    fake_navconfig_logging = types.ModuleType("navconfig.logging")
    fake_navconfig_logging.logging = logging
    sys.modules["navconfig.logging"] = fake_navconfig_logging

from querysource.auth.principal import QSPrincipal
from querysource.exceptions import ParserError
from querysource.models import QueryModel, QueryObject
from querysource.parsers import bigquery, pgsql
from querysource.parsers.bigquery import BigQueryParser
from querysource.parsers.pgsql import pgSQLParser

SQL = "SELECT * FROM public.t {where_cond}"
PLACEHOLDER_SQL = "SELECT * FROM public.t WHERE a = {a} {where_cond}"


class _Connection:
    """Minimal async context manager for parser preprocessing."""

    async def __aenter__(self) -> None:
        """Return the no-op connection."""
        return None

    async def __aexit__(self, *args: object) -> None:
        """Close the no-op connection."""
        return None


class _Redis:
    """Minimal Redis facade used by the parser preprocessing pipeline."""

    async def connection(self) -> _Connection:
        """Return a no-op asynchronous connection context manager."""
        return _Connection()


def _definition(**over: object) -> QueryModel:
    """Build a slug with a saved organisation restriction."""
    values = {
        "query_slug": "s",
        "query_raw": SQL,
        "filtering": {"org": "7"},
        "cond_definition": {},
        **over,
    }
    return QueryModel(**values)


async def _parser(
    parser_cls: type,
    module: object,
    definition: QueryModel | None,
    conditions: dict,
    monkeypatch: pytest.MonkeyPatch,
    *,
    query: str = SQL,
    principal: QSPrincipal | None = None,
    userinfo: dict | None = None,
):
    """Prepare a parser through the real option and condition pipeline."""
    monkeypatch.setattr(module, "HAS_RUST", False)
    parser = parser_cls(
        definition=definition,
        conditions=QueryObject(**conditions),
        query=query,
        principal=principal,
        userinfo=userinfo,
    )
    parser._redis = _Redis()
    await parser.set_options()
    return parser


@pytest.mark.parametrize(
    ("parser_cls", "module", "saved", "caller"),
    [
        (pgSQLParser, pgsql, "org='7'", "n='1'"),
        (BigQueryParser, bigquery, 'org="7"', 'n="1"'),
    ],
)
async def test_saved_filter_is_anded_with_caller_filter(
    parser_cls: type,
    module: object,
    saved: str,
    caller: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both parser dialects retain the slug filter when a caller adds one."""
    definition = _definition()
    parser = await _parser(
        parser_cls,
        module,
        definition,
        {"filter": {"n": "1"}},
        monkeypatch,
    )

    sql = await parser.build_query()

    assert saved in sql
    assert caller in sql
    assert definition.filtering == {"org": "7"}
    assert parser.filter is not definition.filtering


async def test_saved_filter_is_used_without_caller_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    """A saved filter remains active when the caller sends no filter."""
    definition = _definition()
    parser = await _parser(pgSQLParser, pgsql, definition, {}, monkeypatch)

    sql = await parser.build_query()

    assert "org='7'" in sql
    assert definition.filtering == {"org": "7"}


@pytest.mark.parametrize(
    "route",
    ["filter", "where_cond", "filter_options"],
)
@pytest.mark.parametrize(
    "entry",
    [
        {"org": "9"},
        {"org!": "9"},
        {"org": {"<": 9}},
    ],
)
async def test_saved_filter_conflicts_on_every_filter_route(
    route: str,
    entry: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A caller cannot replace a saved-filter column through any filter option."""
    definition = _definition()
    with pytest.raises(ParserError, match="filter on 'org' conflicts"):
        parser = await _parser(
            pgSQLParser,
            pgsql,
            definition,
            {route: entry},
            monkeypatch,
        )
        await parser.build_query()


async def test_saved_filter_conflicts_on_top_level_condition(monkeypatch: pytest.MonkeyPatch) -> None:
    """A caller's top-level condition is checked before slug conditions merge."""
    with pytest.raises(ParserError, match="filter on 'org' conflicts"):
        await _parser(
            pgSQLParser,
            pgsql,
            _definition(cond_definition={"org": "integer"}),
            {"org": 9},
            monkeypatch,
        )


async def test_saved_filter_does_not_conflict_with_definition_conditions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Slug-authored conditions are allowed to mention a saved-filter column."""
    parser = await _parser(
        pgSQLParser,
        pgsql,
        _definition(conditions={"org": "7"}),
        {},
        monkeypatch,
    )

    assert "org='7'" in await parser.build_query()


@pytest.mark.parametrize(
    "conditions",
    [
        {"filter": {"a!": "5"}},
        {"filter": {"a": {"<": 5}}},
        {"filter": {"a": ["<", "x"]}},
    ],
)
async def test_placeholder_rejects_unfaithful_filters(
    conditions: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Suffixes and operator-bearing values cannot be copied into a placeholder."""
    with pytest.raises(ParserError, match="filter on 'a' cannot be applied"):
        parser = await _parser(
            pgSQLParser,
            pgsql,
            _definition(filtering={}, cond_definition={"a": "text"}),
            conditions,
            monkeypatch,
            query=PLACEHOLDER_SQL,
        )
        await parser.build_query()


async def test_placeholder_scalar_is_substituted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain scalar continues to substitute a template placeholder."""
    parser = await _parser(
        pgSQLParser,
        pgsql,
        _definition(filtering={}, cond_definition={"a": "text"}),
        {"filter": {"a": "x"}},
        monkeypatch,
        query=PLACEHOLDER_SQL,
    )

    assert "a = 'x'" in await parser.build_query()


@pytest.mark.parametrize("filtering", ['{"org": "7"}', [{"org": "7"}]])
async def test_non_mapping_saved_filter_is_refused(
    filtering: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A saved filter that cannot be applied fails the query instead of being dropped."""
    with pytest.raises(ParserError, match="saved filter of this query is not a mapping"):
        await _parser(pgSQLParser, pgsql, _definition(filtering=filtering), {}, monkeypatch)


async def test_per_user_filter_still_overwrites_the_same_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The saved-filter merge happens before the existing per-user precedence step."""
    definition = _definition(
        user_filtering=True,
        user_filter_options={
            "rules": [{"column": "org", "attribute": "org"}],
            "program": {"restricted": True},
        },
    )
    parser = await _parser(
        pgSQLParser,
        pgsql,
        definition,
        {},
        monkeypatch,
        principal=QSPrincipal(user_id="7", programs=("default",)),
        userinfo={"org": "9"},
    )

    assert parser.filter["org"] == "9"


@pytest.mark.parametrize(
    "conditions",
    [{"filter": {"!org": "9"}}, {"filter": {"@org": "9"}}, {"!org": "9"}, {"conditions": {"!org": "9"}}],
)
async def test_prefixed_key_cannot_replace_saved_filter(conditions: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """A key prefix is stripped later, so it must count as the saved column."""
    with pytest.raises(ParserError, match="conflicts with the saved filter"):
        await _parser(
            BigQueryParser, bigquery, _definition(cond_definition={"org": "string"}), conditions, monkeypatch
        )


@pytest.mark.parametrize(
    "conditions",
    [
        {"a": ["<", 5]},
        {"a": {"<": 5}},
        {"conditions": {"a": ["<", 5]}},
        {"filter_options": {"a!": 1}},
    ],
)
async def test_placeholder_rejects_unfaithful_values_on_every_route(
    conditions: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The placeholder check is not limited to ``filter``."""
    with pytest.raises(ParserError, match="filter on 'a' cannot be applied"):
        parser = await _parser(
            pgSQLParser,
            pgsql,
            _definition(filtering={}, cond_definition={"a": "text"}),
            conditions,
            monkeypatch,
            query=PLACEHOLDER_SQL,
        )
        await parser.build_query()
