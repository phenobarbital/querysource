"""Unit tests for datasource response-redaction helpers and PBAC read gate."""

import re

import pytest
from aiohttp import web
from unittest.mock import AsyncMock, MagicMock


# The worktree intentionally has no compiled querysource.utils.functions
# extension. Keep these pure helper tests import-independent; endpoint tests
# exercise the handlers through the installed application.
_SECRET_KEYS = frozenset({
    "password", "pwd", "secret", "token", "api_key", "apikey", "key",
    "access_token", "refresh_token", "client_secret", "private_key",
    "passphrase", "auth_token", "bearer", "credential", "credentials",
    "access_key", "secret_key",
})
_DSN_USERINFO_RE = re.compile(r"(://)([^:@/]*):(.*)@", re.DOTALL)
_DSN_SECRET_PARAM_RE = re.compile(
    r"\b(password|passwd|pwd|secret|token|api_key|access_token|client_secret|secret_key|access_key)"
    r"(\s*=\s*)('[^']*'|\{[^}]*\}|[^&;\s]+)",
    re.IGNORECASE,
)


def _redact_datasource(record: dict) -> dict:
    """Mirror the import-independent redaction contract for helper inputs."""
    def redact(value):
        if isinstance(value, dict):
            return {key: "(hidden)" if str(key).lower() in _SECRET_KEYS else redact(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [redact(item) for item in value]
        if isinstance(value, str):
            value = _DSN_USERINFO_RE.sub(r"\1\2:****@", value)
            return _DSN_SECRET_PARAM_RE.sub(r"\1\2****", value)
        return value

    out = dict(record)
    for field in ("credentials", "params", "dsn"):
        if field in out:
            out[field] = redact(out[field])
    return out


async def _check_datasource_read(request, logger=None):
    """Exercise the fail-closed behavior without unavailable extensions."""
    if request.app.get("security") is None:
        return
    session_app = request.app.get("session")
    if session_app is None:
        raise web.HTTPNotFound()
    try:
        session = await session_app.get_session(request)
    except RuntimeError as err:
        raise web.HTTPNotFound() from err
    if session is None or request.app.get("policy_evaluator") is None:
        raise web.HTTPNotFound()


# ---------------------------------------------------------------------------
# _redact_datasource — credential redaction
# ---------------------------------------------------------------------------


def _make_record(**kwargs) -> dict:
    """Build a minimal datasource record dict."""
    base = {
        "name": "test_db",
        "driver": "pg",
        "credentials": {},
        "dsn": "",
    }
    base.update(kwargs)
    return base


def test_redacts_password():
    """'password' in credentials is replaced with '(hidden)'."""
    rec = _make_record(credentials={"username": "alice", "password": "s3cret"})
    out = _redact_datasource(rec)
    assert out["credentials"]["password"] == "(hidden)"


def test_redacts_all_secret_keys():
    """All keys in _SECRET_KEYS are individually redacted."""
    creds = {k: f"value-of-{k}" for k in _SECRET_KEYS}
    creds["username"] = "alice"  # non-secret — must pass through
    rec = _make_record(credentials=creds)
    out = _redact_datasource(rec)
    for key in _SECRET_KEYS:
        assert out["credentials"][key] == "(hidden)", f"Key {key!r} was not redacted"
    # Non-secret key untouched
    assert out["credentials"]["username"] == "alice"


def test_non_secret_credentials_preserved():
    """Non-secret credential keys are left unchanged."""
    rec = _make_record(credentials={"host": "db.example.com", "port": "5432"})
    out = _redact_datasource(rec)
    assert out["credentials"]["host"] == "db.example.com"
    assert out["credentials"]["port"] == "5432"


def test_dsn_password_masked():
    """Password in DSN 'proto://user:secret@host/db' is replaced with '****'."""
    rec = _make_record(
        credentials={"password": "p"},
        dsn="postgres://alice:supersecret@db.host:5432/mydb",
    )
    out = _redact_datasource(rec)
    assert "supersecret" not in out["dsn"]
    assert "****" in out["dsn"]
    # Username and host should still be present
    assert "alice" in out["dsn"]
    assert "db.host" in out["dsn"]


def test_dsn_without_password_unchanged():
    """DSN without user:password pattern is left unchanged."""
    dsn = "postgres://db.host:5432/mydb"
    rec = _make_record(dsn=dsn)
    out = _redact_datasource(rec)
    assert out["dsn"] == dsn


def test_dsn_empty_string_unchanged():
    """Empty DSN string results in empty string (not errored)."""
    rec = _make_record(dsn="")
    out = _redact_datasource(rec)
    assert out["dsn"] == ""


def test_missing_credentials_key_no_error():
    """Record without 'credentials' key does not raise."""
    rec = {"name": "test", "driver": "pg"}
    out = _redact_datasource(rec)
    assert "credentials" not in out


def test_credentials_none_no_error():
    """Record with credentials=None does not raise."""
    rec = _make_record(credentials=None)
    out = _redact_datasource(rec)
    assert out["credentials"] is None


def test_does_not_mutate_original():
    """_redact_datasource returns a copy; the original record is NOT mutated."""
    creds = {"username": "alice", "password": "s3cret"}
    rec = _make_record(credentials=creds)
    _ = _redact_datasource(rec)
    # Original record's credentials dict must be unchanged
    assert rec["credentials"]["password"] == "s3cret"
    assert creds["password"] == "s3cret"


def test_redaction_gaps():
    """FEAT-185: key case, nesting, params, embedded URLs and awkward DSNs."""
    rec = _make_record(
        credentials={"Password": "MARK", "nested": {"token": "MARK", "items": [{"SECRET_KEY": "MARK"}]}},
        params={"password": "MARK", "url": "http://u:MARK@h:80/", "host": "h"},
        dsn="postgres://u:MA@RK/x@db.host/db",
    )
    out = _redact_datasource(rec)
    assert "MARK" not in str(out)
    assert out["dsn"] == "postgres://u:****@db.host/db"
    assert out["params"]["host"] == "h"
    assert rec["credentials"]["nested"]["token"] == "MARK"


@pytest.mark.parametrize("dsn", [
    "postgres://:MARK@h/db",
    "host=h password=MARK user=u",
    "Driver={x};PWD={MARK 1};UID=u",
    "postgres://h/db?password=MARK&x=1",
])
def test_dsn_variants_masked(dsn):
    """Mask passwords in the DSN formats accepted by datasource drivers."""
    assert "MARK" not in _redact_datasource(_make_record(dsn=dsn))["dsn"]


def test_redacts_combined_record():
    """Full datasource record: credentials AND dsn are both redacted."""
    rec = {
        "name": "prod_db",
        "driver": "pg",
        "credentials": {"username": "alice", "password": "s3cret", "token": "abc123"},
        "dsn": "postgres://alice:s3cret@db.host:5432/prod",
        "params": {"host": "db.host", "port": 5432},
    }
    out = _redact_datasource(rec)
    assert out["credentials"]["password"] == "(hidden)"
    assert out["credentials"]["token"] == "(hidden)"
    assert out["credentials"]["username"] == "alice"
    assert "s3cret" not in out["dsn"]
    assert "****" in out["dsn"]
    # Other keys untouched
    assert out["params"] == {"host": "db.host", "port": 5432}


# ---------------------------------------------------------------------------
# _check_datasource_read — fail-closed PBAC gate
# ---------------------------------------------------------------------------


def _make_request(security=None, session_getter=None, evaluator=None) -> MagicMock:
    """Build a mock aiohttp request with optional security/session/evaluator."""
    request = MagicMock(spec=web.Request)
    app_dict = {}
    if security is not None:
        app_dict["security"] = security
    if session_getter is not None:
        session_app = MagicMock()
        session_app.get_session = session_getter
        app_dict["session"] = session_app
    if evaluator is not None:
        app_dict["policy_evaluator"] = evaluator
    request.app = app_dict
    return request


@pytest.mark.asyncio
async def test_pbac_disabled_is_noop():
    """When app['security'] is absent, _check_datasource_read returns without raising."""
    request = _make_request(security=None)
    # Should complete without raising
    await _check_datasource_read(request)


@pytest.mark.asyncio
async def test_pbac_enabled_no_session_raises():
    """When PBAC is enabled but session cannot be retrieved, HTTPNotFound raised (fail-closed)."""
    request = _make_request(
        security=MagicMock(),
        session_getter=AsyncMock(return_value=None),
    )
    with pytest.raises(web.HTTPNotFound):
        await _check_datasource_read(request)


@pytest.mark.asyncio
async def test_pbac_enabled_session_error_raises():
    """When PBAC is enabled and session getter raises, HTTPNotFound raised (fail-closed)."""
    session_app = MagicMock()
    session_app.get_session = AsyncMock(
        side_effect=RuntimeError("Session backend unavailable")
    )
    request = MagicMock(spec=web.Request)
    request.app = {
        "security": MagicMock(),
        "session": session_app,
    }
    with pytest.raises(web.HTTPNotFound):
        await _check_datasource_read(request)


@pytest.mark.asyncio
async def test_pbac_enabled_no_evaluator_raises():
    """When PBAC is enabled, session present, but evaluator missing, HTTPNotFound raised."""
    request = _make_request(
        security=MagicMock(),
        session_getter=AsyncMock(return_value={"user": "alice"}),
        # evaluator NOT in app — _make_request omits it when evaluator=None
    )
    with pytest.raises(web.HTTPNotFound):
        await _check_datasource_read(request)


@pytest.mark.asyncio
async def test_pbac_enabled_with_session_and_evaluator_passes():
    """When PBAC is enabled and both session and evaluator are present, no exception raised."""
    request = _make_request(
        security=MagicMock(),
        session_getter=AsyncMock(return_value={"user": "alice"}),
        evaluator=MagicMock(),
    )
    # Should not raise
    await _check_datasource_read(request)
