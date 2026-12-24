"""Unit tests for PostgreSQL role credentials and DSN selection."""
import logging
import sys
import types

import pytest
from sqlalchemy.engine import make_url

# navconfig.logging performs a module-level socket check. Substitute its
# logging facade only when that check cannot run in an offline sandbox.
try:
    import navconfig.logging  # noqa: F401
except PermissionError:
    logging_module = types.ModuleType("navconfig.logging")
    logging_module.logging = logging
    sys.modules["navconfig.logging"] = logging_module

from querysource import conf, db_roles
from querysource.db_roles import DBRole, build_credentials, role_dsn, role_user

PASSWORD = "p@/:% w#?"
READ_ONLY = {DBRole.EXECUTOR, DBRole.MULTI_READ}


@pytest.fixture
def unset_roles(monkeypatch):
    """Replace every configured credential with the unset state."""
    for role in DBRole:
        monkeypatch.setitem(db_roles._CREDENTIALS, role, None)


@pytest.mark.parametrize("role", list(DBRole))
def test_unset_roles_keep_current_dsn(unset_roles, role):
    """Unset roles return the current configuration DSN object unchanged."""
    assert role_dsn(role) is (conf.asyncpg_url if role in READ_ONLY else conf.default_dsn)


@pytest.mark.parametrize("user,password", [("someone", None), ("someone", ""), (None, "marker"), ("", "marker")])
def test_partial_credentials_fail(user, password):
    """A configured username and password must be supplied together."""
    with pytest.raises(RuntimeError) as exc:
        build_credentials(DBRole.MANAGEMENT, user, password)
    assert "QS_MANAGEMENT_USER" in str(exc.value) and "QS_MANAGEMENT_PWD" in str(exc.value)
    assert "marker" not in str(exc.value) and "someone" not in str(exc.value)


def test_unset_fallback_argument(unset_roles):
    """An explicit fallback is returned unchanged when a role is unset."""
    assert role_dsn(DBRole.DATASOURCES, fallback=conf.asyncpg_url) is conf.asyncpg_url


@pytest.mark.parametrize("user,password", [("", ""), (None, None)])
def test_empty_values_are_unset(user, password):
    """Both empty values are treated as an unset role."""
    assert build_credentials(DBRole.MANAGEMENT, user, password) is None


@pytest.mark.parametrize("role", list(DBRole))
def test_configured_role(monkeypatch, role):
    """Configured roles keep their fallback family's address and expose their user."""
    credentials = build_credentials(role, "role_user", "role_password")
    monkeypatch.setitem(db_roles._CREDENTIALS, role, credentials)

    assert credentials is not None
    assert credentials.user == "role_user"
    assert credentials.host == (conf.PG_HOST if role in READ_ONLY else conf.DBHOST)
    assert credentials.port == (conf.PG_PORT if role in READ_ONLY else conf.DBPORT)
    assert credentials.database == (conf.PG_DATABASE if role in READ_ONLY else conf.DBNAME)
    assert role_user(role) == "role_user"


def test_special_characters():
    """All supported URL variants preserve quoted user credentials when parsed."""
    credentials = build_credentials(DBRole.MANAGEMENT, "user@name", PASSWORD)

    assert credentials is not None
    for url in (credentials.dsn, credentials.sqlalchemy_url, credentials.async_sqlalchemy_url):
        parsed = make_url(url)
        assert parsed.username == "user@name"
        assert parsed.password == PASSWORD


def test_repr_hides_password():
    """Credential representations never disclose the password."""
    credentials = build_credentials(DBRole.MANAGEMENT, "role_user", PASSWORD)

    assert credentials is not None
    assert PASSWORD not in repr(credentials)
