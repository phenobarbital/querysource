"""Redaction of secrets in datasource responses and update validation errors."""

import json
import logging
import sys
import time
import types
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import quote, quote_plus

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from asyncdb.exceptions import DriverError
from datamodel.exceptions import ValidationError

# navigator_session imports navconfig.logging, which probes Logstash during
# module import. Substitute only when that probe is blocked by this sandbox.
try:
    import navconfig.logging  # noqa: F401
except Exception:
    fake_logging = types.ModuleType("navconfig.logging")
    fake_logging.logging = logging
    fake_logging.loglevel = logging.INFO
    sys.modules["navconfig.logging"] = fake_logging

from navigator_session import AUTH_SESSION_OBJECT

from querysource.datasources.handlers import utils as drivers_utils
from querysource.datasources.handlers.datasource import (
    DatasourceView,
    _mask_text,
    _redact_value,
    _secret_values,
)
from querysource.datasources.handlers.utils import DatasourceDrivers

SESSION_TARGETS = (
    "navigator_auth.decorators.get_session",
    "querysource.auth.request_gate.get_session",
    "querysource.datasources.handlers.datasource.get_session",
)


class FakeSession(dict):
    """SessionData-like mapping used by the view decorators."""

    def decode(self, key):
        """Return no decoded user object; the mapping contains the identity."""
        return None


def _session(*groups):
    """Build a fake navigator session with the requested groups."""
    return FakeSession({AUTH_SESSION_OBJECT: {"username": "u", "groups": list(groups)}})


def _patch_sessions(monkeypatch, session):
    """Patch every session getter used by the view and its decorators."""
    for target in SESSION_TARGETS:
        monkeypatch.setattr(target, AsyncMock(return_value=session))


@pytest.mark.parametrize("text", [
    "https://s3cr3t-token@host/x",
    "scott/s3cr3t-token@//db:1521/orcl",
    "bad options {'password': 's3cr3t-token', 'host': 'h'}",
    "postgres://u:s3cr3t-token@h:5432/d",
    'bad options {"password": "s3cr3t-token"}',
    "bad options {'token': 's3cr3t-token'}",
])
def test_mask_text_shapes(text: str) -> None:
    masked = _mask_text(text)
    assert "s3cr3t-token" not in masked


def test_oracle_password_containing_at_is_fully_masked() -> None:
    masked = _mask_text("scott/pa@ss@//db:1521/orcl")
    assert masked == "scott/****@//db:1521/orcl"
    assert "pa@ss" not in masked


def test_mask_text_keeps_host_user_and_database_readable() -> None:
    masked = _mask_text("postgres://u:s3cr3t-token@h:5432/d")
    assert masked == "postgres://u:****@h:5432/d"
    assert _mask_text("scott/s3cr3t-token@//db:1521/orcl") == "scott/****@//db:1521/orcl"
    assert _mask_text("https://s3cr3t-token@host/x") == "https://****@host/x"


@pytest.mark.parametrize("text", ["mail ops@example.com", "postgres://host/db", "/etc/ssl/ca.pem"])
def test_text_without_secrets_is_unchanged(text: str) -> None:
    assert _mask_text(text) == text


def test_known_secrets_are_removed_literally() -> None:
    secret = "Xq7-unknown!format"
    text = f"driver refused the input near {secret} at offset 3"
    assert secret not in _mask_text(text, {secret})


def test_known_secrets_are_removed_in_url_encoded_form() -> None:
    secret = "p@ss w/rd-Secret"
    for form in (quote(secret, safe=""), quote_plus(secret)):
        text = f"connect failed: {form}"
        assert form not in _mask_text(text, {secret})


def test_longer_secret_is_removed_before_its_substring() -> None:
    masked = _mask_text("value abcdefgh", {"abcd", "abcdefgh"})
    assert "abcd" not in masked


def test_secret_values_collects_nested_secrets_and_skips_short_ones() -> None:
    params = {
        "host": "h",
        "password": "ab",
        "options": [{"token": "longtoken"}],
        "credentials": {"client_secret": "nested-secret"},
    }
    assert _secret_values(params) == {"longtoken", "nested-secret"}


def test_redact_value_still_hides_secret_keys() -> None:
    assert _redact_value({"password": "s3cr3t-token"}) == {"password": "(hidden)"}


class _FakeDriver:
    """Minimal stand-in for a datasource driver class used by test_connection."""

    driver = "fake"
    driver_type = "asyncdb"

    def __init__(self, **params):
        self._params = dict(params)
        self.dsn = "fake://user:none@h/d"

    def is_valid(self) -> bool:
        return True

    def params(self) -> dict:
        return dict(self._params)

    def get_parameters(self) -> dict:
        return dict(self._params)


def _failing_asyncdb(message: str):
    """Return an AsyncDB replacement whose construction fails with ``message``."""

    def _raise(*args, **kwargs):
        raise DriverError(message)

    return _raise


@pytest.fixture
async def drivers_client(monkeypatch):
    """Serve only the connection-test route, with a fake driver registry."""
    monkeypatch.setattr(drivers_utils, "SUPPORTED", {"fake": {"driver": _FakeDriver}})
    app = web.Application()
    handler = DatasourceDrivers()
    app.router.add_put("/api/v1/datasources/driver/{driver}", handler.test_connection)
    async with TestClient(TestServer(app)) as cli:
        yield cli


async def test_test_connection_error_hides_submitted_secret(drivers_client, monkeypatch):
    """A driver error echoing the submitted password never reaches the response."""
    secret = "p@ss w/rd-Secret"
    encoded = quote(secret, safe="")
    monkeypatch.setattr(
        drivers_utils,
        "AsyncDB",
        _failing_asyncdb(f"unknown format: {secret} and {encoded} and {quote_plus(secret)}"),
    )
    payload = {"host": "h", "database": "d", "user": "u", "password": secret}

    response = await drivers_client.put("/api/v1/datasources/driver/fake", json=payload)
    body = await response.text()

    assert response.status == 400
    assert secret not in body
    assert encoded not in body
    assert quote_plus(secret) not in body
    assert json.loads(body)["errors"]


@pytest.fixture
async def client():
    """Create the datasource routes without starting a database."""
    app = web.Application()
    app.router.add_view("/api/v1/datasources", DatasourceView)
    app.router.add_view("/api/v1/datasource", DatasourceView)
    app.router.add_view("/api/v1/datasource/{source}", DatasourceView)
    async with TestClient(TestServer(app)) as cli:
        yield cli


class _AsyncContext:
    """Async context manager standing in for a database connection."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def _patch_update_path(monkeypatch, datasource_factory):
    """Route the update branch of ``post`` to a fake record and a fake model class."""
    connection = MagicMock()
    connection.connection = AsyncMock(return_value=_AsyncContext())
    connection.close = AsyncMock()
    monkeypatch.setattr(DatasourceView, "get_connection", MagicMock(return_value=connection))
    monkeypatch.setattr(
        DatasourceView,
        "json_data",
        AsyncMock(return_value={"name": "x", "description": "x", "password": "s3cr3t-token"}),
    )
    driver = MagicMock(auth={}, get_parameters=MagicMock(return_value={}))
    monkeypatch.setattr(DatasourceView, "get_driver", MagicMock(return_value=(driver, "postgres")))
    found = MagicMock()
    found.get = AsyncMock(return_value=MagicMock(to_dict=MagicMock(return_value={"name": "x"})))
    model = MagicMock(side_effect=datasource_factory)
    model.get = found.get
    monkeypatch.setattr("querysource.datasources.handlers.datasource.DataSource", model)


async def test_update_validation_error_is_406(client, monkeypatch):
    """An invalid merged record answers 406 with field names and no submitted value."""
    _patch_sessions(monkeypatch, _session("dba"))
    error = ValidationError("bad record", payload={"password": "s3cr3t-token", "port": "x"})
    _patch_update_path(monkeypatch, error)

    response = await client.post("/api/v1/datasource/x", json={})
    body = await response.text()

    assert response.status == 406
    assert "s3cr3t-token" not in body
    assert json.loads(body)["fields"] == ["password", "port"]


async def test_update_value_error_is_406(client, monkeypatch):
    """A plain ValueError on the update path answers 406 as well."""
    _patch_sessions(monkeypatch, _session("dba"))
    _patch_update_path(monkeypatch, ValueError("bad password s3cr3t-token"))

    response = await client.post("/api/v1/datasource/x", json={})
    body = await response.text()

    assert response.status == 406
    assert "s3cr3t-token" not in body


@pytest.mark.parametrize("params, secret", [
    ({"password": 12345678}, "12345678"),
    ({"dsn": "postgres://u:hunter22@h/d"}, "hunter22"),
    ({"dsn": "host=h password=hunter22"}, "hunter22"),
])
def test_secret_values_covers_numbers_and_dsn(params: dict, secret: str) -> None:
    assert secret in _secret_values(params)


@pytest.mark.parametrize("secret, printed", [
    ("ab/cd ef@gh", "ab/cd%20ef%40gh"),
    ("ab/cd ef@gh", "ab%2fcd%20ef%40gh"),
    ("pa\\ss-word", repr("pa\\ss-word")),
    ("contrase\u00f1a1", json.dumps("contrase\u00f1a1")),
])
def test_encoded_and_escaped_secrets_are_removed(secret: str, printed: str) -> None:
    masked = _mask_text(f"error near {printed}", {secret})
    assert masked.startswith("error near")
    assert printed.strip('"\'') not in masked


@pytest.mark.parametrize("text", [
    '{"password": "ab\\"cdEFgh"}',
    "{'password': 'a\\'b\"cdEFgh'}",
    "{'password': b'cdEFgh'}",
    "{'private_key': 'cdEFgh'}",
    "{'refresh_token': 'cdEFgh'}",
])
def test_quoted_mapping_values_are_fully_masked(text: str) -> None:
    assert "cdEF" not in _mask_text(text)


def test_query_string_email_is_unchanged() -> None:
    text = "https://host?mail=a@b.com"
    assert _mask_text(text) == text


@pytest.mark.parametrize("unit", ["a/", "a.", "'password': '"])
def test_masking_long_input_is_fast(unit: str) -> None:
    text = unit * 20000
    started = time.monotonic()
    _mask_text(text)
    assert time.monotonic() - started < 2.0
