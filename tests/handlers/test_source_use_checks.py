"""Tests for the shared datasource and driver PBAC checks."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web

from querysource.auth import ResourceType
from querysource.handlers.abstract import AbstractHandler
from querysource.handlers.executor import QueryExecutor
from querysource.handlers.multi import QueryHandler


def _handler() -> AbstractHandler:
    """Build a handler without invoking the framework constructor."""
    handler = AbstractHandler.__new__(AbstractHandler)
    handler.logger = MagicMock()
    return handler


def _request(*, security=True) -> MagicMock:
    """Build a minimal request with an application mapping."""
    return MagicMock(spec=web.Request, app={"security": object()} if security else {})


@pytest.mark.parametrize(
    ("provider", "driver"),
    [("db", "db"), ("sales", "bigquery"), ("mysql", "mysql")],
)
async def test_driver_name_rule(provider: str, driver: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve built-in, registered, and unregistered provider names."""
    handler = _handler()
    datasource = SimpleNamespace(driver="bigquery")
    get_datasource = AsyncMock(return_value=datasource if provider == "sales" else False)
    monkeypatch.setattr("querysource.handlers.abstract.QueryConnection", MagicMock())
    from querysource.handlers import abstract
    abstract.QueryConnection.return_value.get_datasource = get_datasource

    assert await handler._source_driver(provider) == driver
    if provider == "db":
        get_datasource.assert_not_awaited()
    elif provider == "sales":
        get_datasource.assert_awaited_once_with("sales")


async def test_lookup_error_is_404() -> None:
    """A datasource lookup failure is logged by exception type and hidden as 404."""
    handler = _handler()
    handler._source_driver = AsyncMock(side_effect=RuntimeError("private lookup detail"))

    with pytest.raises(web.HTTPNotFound):
        await handler._enforce_sources(_request(), ["sales"])

    handler.logger.warning.assert_called_once()
    assert "private lookup detail" not in str(handler.logger.warning.call_args)


async def test_no_lookup_without_pbac(monkeypatch: pytest.MonkeyPatch) -> None:
    """PBAC-disabled requests do not resolve datasource drivers."""
    handler = _handler()
    handler._source_driver = AsyncMock(side_effect=AssertionError("lookup must not run"))
    handler._enforce_pbac = AsyncMock()

    await handler._enforce_sources(_request(security=False), ["sales"])

    handler._source_driver.assert_not_awaited()
    handler._enforce_pbac.assert_not_awaited()


async def test_registered_source_checks_datasource_and_driver() -> None:
    """A registered datasource is checked under its name and actual driver."""
    handler = _handler()
    handler._source_driver = AsyncMock(return_value="bigquery")
    handler._enforce_pbac = AsyncMock()

    await handler._enforce_sources(_request(), ["sales"])

    calls = handler._enforce_pbac.await_args_list
    assert calls[0].kwargs["resource_name"] == "sales"
    assert calls[0].kwargs["resource_type"] == ResourceType.DATASOURCE
    assert calls[1].kwargs["resource_name"] == "bigquery"
    assert calls[1].kwargs["resource_type"] == ResourceType.DRIVER


async def test_explicit_drivers_do_not_replace_resolved_drivers() -> None:
    """Extra drivers are checked together with the drivers of the named sources."""
    handler = _handler()
    handler._source_driver = AsyncMock(return_value="bigquery")
    handler._enforce_pbac = AsyncMock()

    await handler._enforce_sources(_request(), ["sales"], ["mysql"])

    drivers = [
        call.kwargs["resource_name"]
        for call in handler._enforce_pbac.await_args_list
        if call.kwargs["resource_type"] == ResourceType.DRIVER
    ]
    assert drivers == ["bigquery", "mysql"]


async def test_semantic_provider_uses_reported_names() -> None:
    """Semantic provider checks its resolved datasource and driver names."""
    handler = _handler()
    handler._enforce_pbac = AsyncMock()
    query = SimpleNamespace(
        _qs=SimpleNamespace(
            _definition=SimpleNamespace(provider="semantic"),
            _datasource_name="sales",
            _driver="bigquery",
        ),
        # As in QS: the provider class, which holds no resolved names.
        _provider=SimpleNamespace,
    )

    assert await handler._enforce_source_use(_request(), query) == ("sales", "bigquery")
    names = [call.kwargs["resource_name"] for call in handler._enforce_pbac.await_args_list]
    assert names == ["sales", "bigquery"]


def _definition(provider: str, query_raw: str = "") -> SimpleNamespace:
    """Build a loaded child definition."""
    return SimpleNamespace(runtime=SimpleNamespace(provider=provider, query_raw=query_raw))


def _resource(connection: str = "") -> str:
    """Build a minimal semantic resource document."""
    line = f"connection: {connection}\n" if connection else ""
    return f"name: sales\nkind: semantic\n{line}semantic:\n  definition: sales.yaml\n"


async def _child_checks(definitions: dict, queries: dict) -> set[tuple[ResourceType, str]]:
    """Run the MultiQuery child preflight and return what it required."""
    handler = QueryHandler.__new__(QueryHandler)
    handler.logger = MagicMock()
    handler._enforce_pbac = AsyncMock()
    handler._source_driver = AsyncMock(side_effect=lambda name: {"warehouse": "bigquery"}.get(name, name))
    await handler._authorize_children(_request(), definitions, queries)
    return {(c.kwargs["resource_type"], c.kwargs["resource_name"]) for c in handler._enforce_pbac.await_args_list}


async def test_semantic_child_is_checked_as_its_datasource() -> None:
    """A semantic child needs the grants of the datasource its resource reads."""
    definition = _definition("semantic", _resource("warehouse"))

    checked = await _child_checks({"a": definition}, {"a": {"slug": "sales"}})

    assert checked == {(ResourceType.DATASOURCE, "warehouse"), (ResourceType.DRIVER, "bigquery")}


async def test_semantic_child_without_connection_uses_the_default() -> None:
    """Without a connection the names are the ones the semantic provider uses."""
    checked = await _child_checks({"a": _definition("semantic", _resource())}, {"a": {"slug": "sales"}})

    assert checked == {(ResourceType.DATASOURCE, "default"), (ResourceType.DRIVER, "pg")}


async def test_unreadable_semantic_resource_is_404() -> None:
    """A resource that cannot be parsed is not dispatched."""
    with pytest.raises(web.HTTPNotFound):
        await _child_checks({"a": _definition("semantic", "- not a mapping")}, {"a": {"slug": "sales"}})


async def test_raw_pg_admin_child_needs_the_admin_datasource() -> None:
    """The pg_admin driver runs on DB* credentials, so its datasource is required too."""
    checked = await _child_checks({}, {"a": {"query": "SELECT 1", "driver": "pg_admin"}})

    assert checked == {(ResourceType.DATASOURCE, "pg_admin"), (ResourceType.DRIVER, "pg_admin")}


async def test_executor_pg_admin_driver_needs_the_admin_datasource() -> None:
    """The executor route applies the same rule to a raw pg_admin query."""
    handler = QueryExecutor.__new__(QueryExecutor)
    handler._enforce_pbac = AsyncMock()
    query = SimpleNamespace(_query=SimpleNamespace(datasource=None, driver="pg_admin"))

    await handler._enforce_payload(_request(), {"query": "SELECT 1"}, query)

    names = {(c.kwargs["resource_type"], c.kwargs["resource_name"]) for c in handler._enforce_pbac.await_args_list}
    assert (ResourceType.DATASOURCE, "pg_admin") in names


@pytest.mark.parametrize("registered", [True, False])
async def test_raw_driver_naming_a_datasource_needs_its_grants(registered: bool, monkeypatch) -> None:
    """A datasource passed as ``driver`` is checked; a plain driver name is not."""
    handler = _handler()
    handler._enforce_pbac = AsyncMock()
    manager = MagicMock()
    manager.return_value.get_datasource = AsyncMock(
        return_value=SimpleNamespace(driver="pg") if registered else False
    )
    monkeypatch.setattr("querysource.handlers.abstract.QueryConnection", manager)

    await handler._enforce_named_datasource(_request(), "sales")

    names = {(c.kwargs["resource_type"], c.kwargs["resource_name"]) for c in handler._enforce_pbac.await_args_list}
    assert names == ({(ResourceType.DATASOURCE, "sales"), (ResourceType.DRIVER, "pg")} if registered else set())
