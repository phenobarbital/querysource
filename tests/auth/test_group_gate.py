"""Tests for the class-based group authorization gate."""
import logging
import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

# navigator_session imports navconfig.logging, which probes Logstash during
# module import. Substitute only when that probe is blocked by this sandbox.
try:
    import navconfig.logging  # noqa: F401
except Exception:
    fake_logging = types.ModuleType("navconfig.logging")
    fake_logging.logging = logging
    sys.modules["navconfig.logging"] = fake_logging

from navigator_session import AUTH_SESSION_OBJECT, SessionData

from querysource.auth.group_gate import allow_groups


class FakeSession(dict):
    """Dict-like session with a configurable decoded user."""

    def __init__(self, userinfo=None, user=None):
        super().__init__({AUTH_SESSION_OBJECT: userinfo} if userinfo is not None else {})
        self._user = user

    def decode(self, key):
        return self._user


@pytest.fixture
def call(monkeypatch):
    """Return (invoke, method); invoke(session, groups, path) runs a gated view method."""
    method = AsyncMock(return_value={"ok": True})

    async def invoke(session, groups=("dba",), path="/api/v1/datasource", *args):
        method.reset_mock()
        getter = AsyncMock(side_effect=session) if isinstance(session, Exception) else AsyncMock(return_value=session)
        monkeypatch.setattr("querysource.auth.request_gate.get_session", getter)

        class View:
            request = make_mocked_request("PUT", path)

            @allow_groups(*groups)
            async def write(self, *method_args):
                return await method(*method_args)

        return await View().write(*args)

    return invoke, method


@pytest.mark.asyncio
@pytest.mark.parametrize("group", ["superuser", "dba", "DBA"])
async def test_allows_each_group(call, group):
    """Allowed groups reach the method with its arguments and result intact."""
    invoke, method = call
    result = await invoke(FakeSession({"groups": [group]}), ("superuser", "dba"), "/ok", "value")

    assert result == {"ok": True}
    method.assert_awaited_once_with("value")


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", [True, "true", 1])
async def test_superuser_flag(call, flag):
    """Only a literal true superuser flag satisfies the superuser allowance."""
    invoke, method = call
    session = FakeSession({"superuser": flag})
    if flag is True:
        result = await invoke(session, ("superuser",))
        assert result == {"ok": True}
        method.assert_awaited_once()
    else:
        with pytest.raises(web.HTTPForbidden):
            await invoke(session, ("superuser",))
    with pytest.raises(web.HTTPForbidden):
        await invoke(FakeSession({"superuser": True}), ("dba",))


@pytest.mark.asyncio
async def test_denies_other_group(call, caplog):
    """An identified caller outside the allowed groups receives one 403 warning."""
    invoke, method = call
    with caplog.at_level(logging.WARNING, logger="querysource.auth.group_gate"):
        with pytest.raises(web.HTTPForbidden):
            await invoke(FakeSession({"username": "alice", "groups": ["reader"]}))

    method.assert_not_awaited()
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "Unauthorized access attempt" in warnings[0].message
    assert "method='PUT'" in warnings[0].message
    assert "path='/api/v1/datasource'" in warnings[0].message
    assert "user='alice'" in warnings[0].message


@pytest.mark.asyncio
@pytest.mark.parametrize("session", [None, FakeSession()])
async def test_denies_without_identity(call, session):
    """Missing and empty sessions fail closed with 401."""
    invoke, method = call
    with pytest.raises(web.HTTPUnauthorized):
        await invoke(session)
    method.assert_not_awaited()


@pytest.mark.asyncio
async def test_denies_without_identity_when_session_system_is_unavailable(call):
    """A session resolver runtime error yields the same 401 denial."""
    invoke, method = call
    with pytest.raises(web.HTTPUnauthorized):
        await invoke(RuntimeError())
    method.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("groups, allowed", [("dba", True), ("ex_dba_revoked", False), (None, False), ({"dba": 1}, False)])
async def test_group_shapes(call, groups, allowed):
    """Only supported complete group names grant access."""
    invoke, method = call
    session = FakeSession({"groups": groups})
    if allowed:
        result = await invoke(session)
        assert result == {"ok": True}
        method.assert_awaited_once()
    else:
        with pytest.raises(web.HTTPForbidden):
            await invoke(session)
        method.assert_not_awaited()


@pytest.mark.asyncio
async def test_user_object_fallback(call):
    """Decoded-user groups are used only when userinfo has no groups key."""
    invoke, method = call
    user = SimpleNamespace(groups=[SimpleNamespace(group_name="DBA")], username="dba-user")
    result = await invoke(FakeSession({"username": "dba-user"}, user))

    assert result == {"ok": True}
    method.assert_awaited_once()


@pytest.mark.asyncio
async def test_log_is_single_line(call, caplog):
    """Request and identity newlines are represented safely in the denial log."""
    invoke, method = call
    with caplog.at_level(logging.WARNING, logger="querysource.auth.group_gate"):
        with pytest.raises(web.HTTPForbidden):
            await invoke(FakeSession({"username": "mallory\nforged", "groups": []}), path="/bad\npath")

    method.assert_not_awaited()
    assert len(caplog.records) == 1
    assert "\n" not in caplog.records[0].message


@pytest.mark.asyncio
@pytest.mark.parametrize("userinfo", [{"groups": ["dba"]}, {"superuser": True}])
async def test_real_session_data(call, userinfo):
    """The real session type is a MutableMapping, not a dict; its userinfo must still be read."""
    invoke, method = call
    session = SessionData(data={AUTH_SESSION_OBJECT: userinfo})
    assert not isinstance(session, dict)

    result = await invoke(session, ("superuser", "dba"))

    assert result == {"ok": True}
    method.assert_awaited_once()


def test_requires_a_group():
    """Decorating without a usable allowed group fails immediately."""
    with pytest.raises(ValueError):
        allow_groups()
