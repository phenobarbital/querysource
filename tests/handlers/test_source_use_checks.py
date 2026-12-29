"""Tests for the shared datasource and driver PBAC checks."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web

from querysource.auth import ResourceType
from querysource.handlers.abstract import AbstractHandler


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
