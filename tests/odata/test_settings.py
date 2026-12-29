"""Tests for OData configuration and validation."""

import pytest

from querysource import conf


@pytest.fixture
def enabled_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set a complete valid configuration."""
    values = {
        "ODATA_ENABLED": True,
        "ODATA_BASE_URL": "https://api.example.test:8443/odata",
        "ODATA_RESOURCE_URI": None,
        "ODATA_AUTHORIZATION_URI": "https://login.example.test/authorize",
        "ODATA_PAGE_SIZE": 5000,
        "ODATA_SCHEMA_CACHE_TTL": 900,
    }
    for name, value in values.items():
        monkeypatch.setattr(conf, name, value)


def test_disabled_skips_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled OData does not require configuration."""
    monkeypatch.setattr(conf, "ODATA_ENABLED", False)
    monkeypatch.setattr(conf, "ODATA_BASE_URL", None)
    conf.validate_odata_settings()


def test_odata_base_urls(enabled_settings: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A valid service root derives its origin, including its port."""
    conf.validate_odata_settings()
    assert conf.odata_resource_uri() == "https://api.example.test:8443"
    monkeypatch.setattr(conf, "ODATA_RESOURCE_URI", "https://api.example.test:8443")
    conf.validate_odata_settings()
    assert conf.odata_resource_uri() == "https://api.example.test:8443"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ODATA_BASE_URL", None),
        ("ODATA_BASE_URL", "http://api.example.test/odata"),
        ("ODATA_BASE_URL", "https://user:secret@api.example.test/odata"),
        ("ODATA_BASE_URL", "https://api.example.test/odata?x=1"),
        ("ODATA_BASE_URL", "https://api.example.test/odata#fragment"),
        ("ODATA_BASE_URL", "https://api.example.test"),
        ("ODATA_BASE_URL", "https:///odata"),
        ("ODATA_BASE_URL", "https://[invalid/odata"),
        ("ODATA_RESOURCE_URI", "https://different.example.test"),
        ("ODATA_AUTHORIZATION_URI", None),
        ("ODATA_AUTHORIZATION_URI", "http://login.example.test/authorize"),
        ("ODATA_AUTHORIZATION_URI", "https:///authorize"),
        ("ODATA_PAGE_SIZE", 0),
        ("ODATA_PAGE_SIZE", -1),
        ("ODATA_SCHEMA_CACHE_TTL", -1),
    ],
)
def test_invalid_settings(
    enabled_settings: None, monkeypatch: pytest.MonkeyPatch, name: str, value: object
) -> None:
    """Invalid settings identify the setting without exposing URL credentials."""
    monkeypatch.setattr(conf, name, value)
    with pytest.raises(ValueError, match=name) as exc:
        conf.validate_odata_settings()
    assert "secret" not in str(exc.value)


def test_zero_cache_ttl(enabled_settings: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero is an allowed cache lifetime."""
    monkeypatch.setattr(conf, "ODATA_SCHEMA_CACHE_TTL", 0)
    conf.validate_odata_settings()
