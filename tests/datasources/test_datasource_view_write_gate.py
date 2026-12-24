"""HTTP-level tests for the DatasourceView write group gate."""

from pathlib import Path
import logging
import sys
import types
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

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

from querysource.auth import setup_pbac
from querysource.datasources.handlers.datasource import DatasourceView

POLICY_DIR = Path(__file__).parents[2] / "policies"
SESSION_TARGETS = (
    "navigator_auth.decorators.get_session",
    "querysource.auth.request_gate.get_session",
    "querysource.datasources.handlers.datasource.get_session",
)
WRITES = [
    ("put", "/api/v1/datasource"),
    ("post", "/api/v1/datasource/x"),
    ("delete", "/api/v1/datasource/x"),
]


class FakeSession(dict):
    """SessionData-like mapping used by the view decorators."""

    def decode(self, key):
        """Return no decoded user object; the mapping contains the identity."""
        return None


def _session(*groups):
    """Build a fake navigator session with the requested groups."""
    return FakeSession({AUTH_SESSION_OBJECT: {"username": "u", "groups": list(groups)}})


@pytest.fixture
async def client():
    """Create the datasource routes without starting a database."""
    app = web.Application()
    app.router.add_view("/api/v1/datasources", DatasourceView)
    app.router.add_view("/api/v1/datasource", DatasourceView)
    app.router.add_view("/api/v1/datasource/{source}", DatasourceView)
    async with TestClient(TestServer(app)) as cli:
        yield cli


def _patch_sessions(monkeypatch, session):
    """Patch every session getter used by the view and its decorators."""
    for target in SESSION_TARGETS:
        monkeypatch.setattr(target, AsyncMock(return_value=session))


def _patch_persistence(monkeypatch):
    """Make a reached persistence layer observable without opening a database."""
    connection = MagicMock()
    connection.connection = AsyncMock(side_effect=RuntimeError("persistence reached"))
    connection.close = AsyncMock()
    get_connection = MagicMock(return_value=connection)
    monkeypatch.setattr(DatasourceView, "get_connection", get_connection)
    monkeypatch.setattr(
        DatasourceView,
        "json_data",
        AsyncMock(return_value={"name": "x", "description": "x", "driver": "postgres"}),
    )
    driver = MagicMock(auth={}, get_parameters=MagicMock(return_value={}))
    monkeypatch.setattr(DatasourceView, "get_driver", MagicMock(return_value=(driver, "postgres")))
    return get_connection


@pytest.mark.parametrize(("method", "path"), WRITES)
@pytest.mark.parametrize("groups", [None, ("analysts",)])
async def test_write_denied(client, monkeypatch, method, path, groups):
    """Anonymous and non-writer identities are rejected before persistence."""
    _patch_sessions(monkeypatch, _session(*groups) if groups else None)
    get_connection = _patch_persistence(monkeypatch)

    response = await getattr(client, method)(path, json={})

    assert response.status == (401 if groups is None else 403)
    get_connection.assert_not_called()


@pytest.mark.parametrize("group", ["superuser", "admin", "dba"])
@pytest.mark.parametrize(("method", "path"), WRITES)
async def test_write_allowed(client, monkeypatch, method, path, group):
    """Each configured writer reaches the persistence layer."""
    _patch_sessions(monkeypatch, _session(group))
    get_connection = _patch_persistence(monkeypatch)

    await getattr(client, method)(path, json={})

    get_connection.assert_called_once()


async def test_dba_with_shipped_policy(client, monkeypatch):
    """DBAs pass the PBAC read check while analysts fail the write gate."""
    setup_pbac(client.server.app, policy_dir=str(POLICY_DIR))
    _patch_sessions(monkeypatch, _session("dba"))
    dba_connection = _patch_persistence(monkeypatch)

    await client.post("/api/v1/datasource/x", json={})

    dba_connection.assert_called_once()

    _patch_sessions(monkeypatch, _session("analysts"))
    analysts_connection = _patch_persistence(monkeypatch)
    response = await client.post("/api/v1/datasource/x", json={})

    assert response.status == 403
    analysts_connection.assert_not_called()


async def test_get_not_gated(client, monkeypatch):
    """The write gate does not reject a read request from an analyst."""
    _patch_sessions(monkeypatch, _session("analysts"))
    get_connection = _patch_persistence(monkeypatch)

    await client.get("/api/v1/datasources")

    get_connection.assert_called_once()
