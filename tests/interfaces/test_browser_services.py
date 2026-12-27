"""Regression tests for browser service imports and error handling."""

import sys
from unittest.mock import AsyncMock, Mock, patch

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from selenium.common.exceptions import TimeoutException

from querysource.exceptions import ConfigError, DriverError
from querysource.interfaces import selenium_service
from querysource.interfaces.playwright_service import PlaywrightService
from querysource.interfaces.selenium_service import SeleniumService


@pytest.mark.parametrize("service", [PlaywrightService, SeleniumService])
def test_unsupported_selector(service: type[PlaywrightService] | type[SeleniumService]) -> None:
    """Both services reject unknown selector types as configuration errors."""
    with pytest.raises(ConfigError, match="Attribute unknown"):
        service().check_by_attribute(("unknown", "submit"))


async def test_playwright_missing_page() -> None:
    """Reading content before opening a page reports a driver error."""
    with pytest.raises(DriverError, match="No page available"):
        await PlaywrightService().get_soup()


@pytest.mark.parametrize("service", [PlaywrightService, SeleniumService])
async def test_navigation_error(service: type[PlaywrightService] | type[SeleniumService]) -> None:
    """Navigation failures retain the underlying exception for diagnostics."""
    browser = service()
    error = RuntimeError("navigation failed")
    if isinstance(browser, PlaywrightService):
        browser.page = AsyncMock()
        browser.page.goto.side_effect = error
    else:
        browser._driver = Mock()
        browser._driver.get.side_effect = error
    with pytest.raises(DriverError, match="navigation failed") as caught:
        await browser.get_page("https://example.test")
    assert caught.value.__cause__ is error


async def test_playwright_timeout() -> None:
    """Exhausted navigation retries preserve the Playwright timeout as the cause."""
    service = PlaywrightService()
    error = PlaywrightTimeoutError("navigation timed out")
    service.page = AsyncMock()
    service.page.goto.side_effect = error
    with pytest.raises(TimeoutError, match="example.test") as caught:
        await service.get_page("https://example.test", retries=1)
    assert caught.value.__cause__ is error


async def test_selenium_timeout() -> None:
    """A missing fallback element must not mask the original navigation timeout."""
    service = SeleniumService()
    error = TimeoutException("navigation timed out")
    service._driver = Mock()
    service._driver.get.side_effect = error
    with patch.object(selenium_service, "WebDriverWait") as wait:
        wait.return_value.until.side_effect = TimeoutException("element absent")
        with pytest.raises(TimeoutError, match="example.test after 2 attempts") as caught:
            await service.get_page("https://example.test", retries=2, backoff_delay=0)
    assert caught.value.__cause__ is error
    assert service._driver.get.call_count == 2


async def test_selenium_challenge_button() -> None:
    """The challenge button is looked up by locator and then held."""
    service = SeleniumService()
    service._driver = Mock()
    service._driver.get.side_effect = TimeoutException("navigation timed out")
    service._wait = Mock()
    button = service._driver.find_element.return_value
    with (
        patch.object(selenium_service, "WebDriverWait") as wait,
        patch.object(selenium_service, "ActionChains") as actions,
        patch.object(service, "_execute_scroll") as scroll,
    ):
        wait.return_value.until.side_effect = lambda condition: condition(service._driver)
        await service.get_page("https://example.test", retries=1)
    actions.return_value.click_and_hold.assert_called_once_with(button)
    scroll.assert_called_once_with()


@pytest.mark.parametrize("service", [PlaywrightService, SeleniumService])
async def test_navigation_keeps_config_error(service: type[PlaywrightService] | type[SeleniumService]) -> None:
    """Configuration errors are not rewrapped as driver errors."""
    browser = service()
    error = ConfigError("bad selector")
    if isinstance(browser, PlaywrightService):
        browser.page = AsyncMock()
        browser.page.goto.side_effect = error
    else:
        browser._driver = Mock()
        browser._driver.get.side_effect = error
    with pytest.raises(ConfigError) as caught:
        await browser.get_page("https://example.test")
    assert caught.value is error


async def test_standard_selenium_without_extensions(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default driver needs neither optional extension nor a real browser in this test."""
    monkeypatch.setitem(sys.modules, "seleniumwire", None)
    monkeypatch.setitem(sys.modules, "undetected_chromedriver", None)
    with (
        patch.object(selenium_service, "ChromeDriverManager"),
        patch.object(selenium_service.selenium_driver, "Chrome") as chrome,
    ):
        assert await SeleniumService().get_driver() is chrome.return_value
    assert "seleniumwire_options" not in chrome.call_args.kwargs


@pytest.mark.parametrize(
    ("flag", "module", "package"),
    [
        ("use_wire", "seleniumwire", "selenium-wire"),
        ("use_undetected", "undetected_chromedriver", "undetected-chromedriver"),
    ],
)
async def test_missing_selenium_extension(
    flag: str, module: str, package: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enabling an unavailable extension identifies the package to install."""
    monkeypatch.setitem(sys.modules, module, None)
    service = SeleniumService(**{flag: True})
    with pytest.raises(ConfigError, match=package):
        await service.get_driver()
