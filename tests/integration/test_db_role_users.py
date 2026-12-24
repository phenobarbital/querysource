"""FEAT-187: each role connects to a real PostgreSQL with its own user (opt-in).

Runs only when ``QS_TEST_POSTGRES_DSN`` points at an isolated test database whose user can create roles.
"""
from __future__ import annotations

import os
import secrets
from urllib.parse import urlsplit

import pytest
from asyncdb import AsyncDB
from asyncpg.exceptions import InsufficientPrivilegeError

from querysource import db_roles
from querysource.db_roles import DBRole, RoleCredentials, role_dsn
from querysource.interfaces.guarded_sql import execute_guarded
from querysource.queries.executor import Executor
from querysource.queries.obj import QueryObject

POSTGRES_DSN = os.environ.get("QS_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(not POSTGRES_DSN, reason="QS_TEST_POSTGRES_DSN not set")


def _credentials(role: DBRole, suffix: str) -> RoleCredentials:
    """Return a new user for a role, at the address of the test database."""
    url = urlsplit(POSTGRES_DSN)
    return RoleCredentials(
        role=role,
        user=f"qs_{role.value}_{suffix}",
        password=secrets.token_hex(16),
        host=url.hostname,
        port=url.port or 5432,
        database=url.path.lstrip("/"),
    )


async def _current_user(dsn: str) -> str:
    """Return PostgreSQL's authenticated user for ``dsn``."""
    database = AsyncDB("pg", dsn=dsn)
    return await _database_user(database)


async def _database_user(database: AsyncDB) -> str:
    """Return PostgreSQL's authenticated user for an AsyncDB instance."""
    async with await database.connection() as connection:
        return await connection.engine().fetchval("SELECT current_user")


@pytest.fixture
async def role_schema(monkeypatch):
    """Create role users and a schema with table ``t(who text)``; yield the schema name."""
    suffix = secrets.token_hex(4)
    schema = f"qs_roles_{suffix}"
    credentials = {role: _credentials(role, suffix) for role in DBRole}
    created_roles: list[RoleCredentials] = []
    database = AsyncDB("pg", dsn=POSTGRES_DSN)

    async with await database.connection() as connection:
        raw = connection.engine()
        try:
            try:
                for credentials_for_role in credentials.values():
                    await raw.execute(
                        f"CREATE ROLE {credentials_for_role.user} LOGIN "
                        f"PASSWORD '{credentials_for_role.password}'"
                    )
                    created_roles.append(credentials_for_role)
            except InsufficientPrivilegeError:
                pytest.skip("QS_TEST_POSTGRES_DSN user cannot CREATE ROLE")

            await raw.execute(f"CREATE SCHEMA {schema}")
            await raw.execute(f"CREATE TABLE {schema}.t (who text)")
            for credentials_for_role in credentials.values():
                await raw.execute(f"GRANT USAGE ON SCHEMA {schema} TO {credentials_for_role.user}")
            for role in (DBRole.EXECUTOR, DBRole.MULTI_READ):
                await raw.execute(f"GRANT SELECT ON {schema}.t TO {credentials[role].user}")
            await raw.execute(f"GRANT SELECT, INSERT ON {schema}.t TO {credentials[DBRole.MULTI_WRITE].user}")
            for role, credentials_for_role in credentials.items():
                monkeypatch.setitem(db_roles._CREDENTIALS, role, credentials_for_role)
            yield schema
        finally:
            await raw.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            for credentials_for_role in created_roles:
                await raw.execute(f"DROP OWNED BY {credentials_for_role.user}")
                await raw.execute(f"DROP ROLE IF EXISTS {credentials_for_role.user}")


@pytest.mark.parametrize("role", list(DBRole))
async def test_role_dsn_user(role_schema: str, role: DBRole):
    """Each configured role authenticates with its own PostgreSQL user."""
    assert await _current_user(role_dsn(role)) == db_roles._CREDENTIALS[role].user


async def test_reader_classes(role_schema: str):
    """Executor and QueryObject default PostgreSQL drivers use their role users."""
    executor = Executor()
    _, executor_database = await executor.default_driver("pg")
    assert await _database_user(executor_database) == db_roles._CREDENTIALS[DBRole.EXECUTOR].user

    query = QueryObject("multi", {"query": "SELECT 1"})
    _, query_database = await query.default_driver("pg")
    assert await _database_user(query_database) == db_roles._CREDENTIALS[DBRole.MULTI_READ].user


async def test_write_role(role_schema: str):
    """The guarded writer inserts rows as the configured MultiQuery write user."""
    await execute_guarded([f"INSERT INTO {role_schema}.t SELECT current_user"])

    database = AsyncDB("pg", dsn=POSTGRES_DSN)
    async with await database.connection() as connection:
        assert await connection.engine().fetchval(f"SELECT who FROM {role_schema}.t") == db_roles._CREDENTIALS[
            DBRole.MULTI_WRITE
        ].user


async def test_executor_cannot_write(role_schema: str):
    """The executor role cannot insert into the schema test table."""
    database = AsyncDB("pg", dsn=role_dsn(DBRole.EXECUTOR))
    async with await database.connection() as connection:
        with pytest.raises(InsufficientPrivilegeError):
            await connection.engine().execute(f"INSERT INTO {role_schema}.t SELECT current_user")
