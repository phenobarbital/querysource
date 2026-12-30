"""Unit tests for pgDriver.override_for() and credential_prefix (TASK-636)."""
from unittest.mock import MagicMock

import pytest

from querysource.auth.credentials import ResolvedCredentials
from querysource.datasources.drivers.pg import pgDriver


@pytest.fixture
def driver():
    d = pgDriver(
        dsn="postgres://u:p@h:5432/db",
        host="h", port=5432, database="db", user="u", password="p",
    )
    return d


class TestOverrideFor:
    def test_no_app_is_no_override(self, driver):
        """override_for(app=None) keeps the datasource's own credentials."""
        assert driver.override_for({"username": "x"}, None) is None

    def test_no_resolver_is_no_override(self, driver):
        """An app without 'credential_resolver' gives no override."""
        assert driver.override_for({"username": "x"}, {}) is None

    def test_resolver_returns_creds(self, driver):
        """A user override is returned as resolved."""
        resolved = ResolvedCredentials(
            host="resolved-host", port=6543, user="ru", password="rp",
            database="rd", source="user-override",
        )
        resolver = MagicMock()
        resolver.resolve.return_value = resolved
        assert driver.override_for({"username": "x"}, {"credential_resolver": resolver}) is resolved

    def test_default_tier_is_excluded(self, driver):
        """Default-tier credentials are never an override."""
        resolver = MagicMock()
        resolver.resolve.return_value = ResolvedCredentials(
            host="h2", port=1, user="u2", password="p2", database="d2", source="default:PG",
        )
        assert driver.override_for({"username": "x"}, {"credential_resolver": resolver}) is None

    def test_resolver_exception_is_no_override(self, driver):
        """resolver.resolve() raising must not propagate."""
        resolver = MagicMock()
        resolver.resolve.side_effect = RuntimeError("boom")
        assert driver.override_for({"username": "x"}, {"credential_resolver": resolver}) is None

    def test_credential_profile_extracted_from_userinfo(self, driver):
        """credential_profile is pulled from session userinfo and forwarded."""
        resolver = MagicMock()
        resolver.resolve.return_value = None
        session = {"user": {"credential_profile": "analytics-readonly"}}
        driver.override_for(session, {"credential_resolver": resolver})
        resolver.resolve.assert_called_once_with(
            prefix="PG", session=session, credential_profile="analytics-readonly",
        )


class TestCredentialPrefix:
    def test_pg_default(self):
        """pgDriver.credential_prefix == 'PG'."""
        from querysource.datasources.drivers.pg import pgDriver as _pg
        assert _pg.credential_prefix == "PG"

    def test_postgres(self):
        """postgresDriver.credential_prefix == 'PG'."""
        from querysource.datasources.drivers.postgres import postgresDriver
        assert postgresDriver.credential_prefix == "PG"

    def test_pg_admin(self):
        """pg_adminDriver.credential_prefix == 'DB'."""
        from querysource.datasources.drivers.pg_admin import pg_adminDriver
        assert pg_adminDriver.credential_prefix == "DB"
