"""Connections.

Manage Database connections and supporting datasources.
"""
import asyncio
import copy
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Union

from aiohttp import web
from asyncdb import AsyncDB, AsyncPool
from asyncdb.drivers.pg import pg
from asyncdb.exceptions import DriverError, ProviderError
from asyncdb.utils import cPrint
from datamodel.exceptions import ValidationError
from datamodel.parsers.json import JSONContent
from navigator.applications.base import BaseApplication
from navigator.types import WebApp

from .conf import (
    DB_IDLE_IN_TRANSACTION_TIMEOUT,
    DB_KEEPALIVE_IDLE,
    DB_POOL_MAX_INACTIVE,
    DB_SESSION_TIMEOUT,
    POSTGRES_MAX_CONNECTIONS,
    POSTGRES_MIN_CONNECTIONS,
    POSTGRES_TIMEOUT,
    QUERYSET_REDIS,
    asyncpg_url,
)
from .db_roles import DBRole, role_credentials, role_dsn, role_user
from .exceptions import ConfigError
from .interfaces.connections import DATASOURCES, Connection
from .types import Singleton


class QueryConnection(Connection, metaclass=Singleton):
    """QueryConnection.

    TODO: QueryConnection will be affected by environment
    (get connection params from enviroment)
    """
    pgargs: dict = {
        "min_size": 2,
        # asyncpg max_inactive_connection_lifetime (seconds): the pool
        # closes its own idle connections before the server reaps them.
        "max_inactive_timeout": DB_POOL_MAX_INACTIVE,
        "server_settings": {
            "application_name": "QS.Master",
            "client_min_messages": "notice",
            "jit": "on",
            "effective_cache_size": "2147483647",
            "tcp_keepalives_idle": f"{DB_KEEPALIVE_IDLE}",
            "idle_in_transaction_session_timeout": f"{DB_IDLE_IN_TRANSACTION_TIMEOUT}",
            "idle_session_timeout": f"{DB_SESSION_TIMEOUT}"
        }
    }

    def __init__(self, **kwargs):
        if hasattr(self, '__initialized__'):
            if self.__initialized__ is True:  # pylint: disable=E0203
                return  # already configured.
        self.pgargs = copy.deepcopy(type(self).pgargs)
        Connection.__init__(self, **kwargs)
        self.__initialized__ = True
        self._postgres = None
        self._connected: bool = False
        self.lazy: bool = kwargs.get('lazy', False)
        self._redis: Callable = None
        # Cache (redis) AsyncDB instances are constructed eagerly but without
        # an explicit loop — they bind to the running loop on first connect,
        # which is aiohttp's loop.
        self.start_cache(QUERYSET_REDIS)
        self._json = JSONContent()
    async def __aenter__(self) -> "QueryConnection":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        try:
            await self.stop()
        except Exception as err:  # pylint: disable=W0703
            self.logger.error(err)


    def start_cache(self, dsn):
        self._redis = AsyncDB(
            'redis',
            dsn=dsn,
        )

    def pool(self):
        return self._postgres

    def is_connected(self):
        return bool(self._connected)

    @property
    def connected(self):
        return bool(self._connected)

    async def in_cache(self, key: str) -> Any:
        try:
            async with await self._redis.connection() as conn:
                return await conn.exists(key)
        except (ProviderError, DriverError):
            return False

    async def from_cache(self, key: str) -> Any:
        try:
            async with await self._redis.connection() as conn:
                return await conn.get(key)
        except asyncio.TimeoutError:
            # trying to reconect:
            try:
                self.start_cache(QUERYSET_REDIS)
                async with await self._redis.connection() as conn:
                    return await conn.get(key)
            except Exception as exc:
                self.logger.exception(
                    f"Failure on REDIS Cache: {exc}"
                )
                return False
        except (ProviderError, DriverError):
            return False

    async def acquire(self):
        """acquire.

        Getting a connection from Pool.
        """
        return await self._postgres.acquire()

    def get_connection(
        self,
        driver: str = 'pg',
        evt: asyncio.AbstractEventLoop = None,
        *,
        dsn: str | None = None,
    ) -> AsyncDB:
        """Useful for internal connections of QS.
        """
        if self.lazy is True:
            self.pgargs['server_settings']['application_name'] = 'QS.Lazy'
        return super().get_connection(driver=driver, evt=evt, dsn=dsn)

    async def definition_connection(self) -> AbstractAsyncContextManager[pg]:
        """Acquire metadata access bound to the running loop.

        On the master (HTTP) loop, with an active pool, reuses that pool
        via the existing ``acquire()`` — the same connection-sharing every
        other internal QS lookup already relies on. On any other loop
        (threaded/scheduler execution, a different worker's loop) creates
        a fresh, standalone connection bound to the *current* running loop
        via ``get_connection()`` and releases it on ``async with`` exit
        (``pg.connection()`` "always creates a fresh connection since
        __aexit__ closes it" — verified in the installed asyncdb driver).
        Never reuses the HTTP-loop pool from a different loop (AC-5); never
        mutates ``self.pgargs`` (``get_connection()`` only reads it).
        """
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError as ex:
            raise RuntimeError(
                "definition_connection must be called from a running event loop"
            ) from ex
        if self._postgres is not None and current_loop is self._loop:
            return await self._postgres.acquire()
        db = self.get_connection(driver='pg', evt=current_loop)
        return await db.connection()

    def setup(self, app: web.Application) -> web.Application:
        if isinstance(app, BaseApplication):  # migrate to BaseApplication (on types)
            self.app = app.get_app()
        elif isinstance(app, WebApp):
            self.app = app  # register the app into the Extension
        else:
            raise TypeError(
                f"Invalid type for Application Setup: {app}:{type(app)}"
            )
        ### startup and shutdown:
        self.app.on_startup.append(
            self.start
        )
        self.app.on_shutdown.append(
            self.stop
        )
        self.app['qs_connection'] = self
        return self.app

    def _log_db_roles(self) -> None:
        """Log the PostgreSQL user of each role, never its password or DSN."""
        for role in DBRole:
            origin = "configured" if role_credentials(role) is not None else "fallback"
            self.logger.info("PostgreSQL role %s: user=%s (%s)", role.value, role_user(role), origin)

    async def _fetch_datasources(self) -> list:
        """Return the rows of public.datasources, using the datasources user.

        Raises:
            ConfigError: The query failed.
        """
        dsn = role_dsn(DBRole.DATASOURCES)
        if dsn == role_dsn(DBRole.MANAGEMENT):
            connection = await self._postgres.acquire()
        else:
            connection = await self.get_connection(driver='pg', evt=self._loop, dsn=dsn).connection()
        async with connection as conn:
            result, error = await conn.query("SELECT * FROM public.datasources;")
            if error:
                raise ConfigError(
                    f'Error on Starting QuerySource: {error!s}'
                )
            return result

    async def start(self, app: Union[web.Application, None] = None):
        """
         Create the default connection for Postgres.
         Create the connection to the database cache (redis).
         Also, reading the existing datasources in a list.
        """
        # We are guaranteed to be inside aiohttp's running loop here.
        loop = asyncio.get_running_loop()
        self._loop = loop
        self._log_db_roles()
        if self.lazy is True:
            self.logger.debug(':: Starting QuerySource in Lazy Mode ::')
            # # lazy mode: create a simple database connector
            try:
                self.pgargs['server_settings']['application_name'] = 'QS.Lazy'
                self._connection = AsyncDB(
                    'pg',
                    dsn=asyncpg_url,
                    loop=loop,
                    timeout=int(POSTGRES_TIMEOUT),
                    **self.pgargs
                )
                await self._connection.connection()
            except Exception as err:
                self.logger.exception(err)
                raise ConfigError(
                    f"Unable to Connect to Database. {err}"
                ) from err
        else:
            cPrint(
                ':: Starting QuerySource in Master Mode ::',
                level='DEBUG'
            )
            self.logger.debug(':: Starting QuerySource in Master Mode ::')
            # pgpool (postgres)
            self.pgargs['min_size'] = POSTGRES_MIN_CONNECTIONS
            self.pgargs['max_clients'] = POSTGRES_MAX_CONNECTIONS
            self.logger.debug(' :: Starting PostgreSQL with parameters ::')
            self.logger.debug(f"{self.pgargs!r}")
            try:
                self._postgres = AsyncPool(
                    'pg',
                    dsn=role_dsn(DBRole.MANAGEMENT),
                    loop=loop,
                    timeout=int(POSTGRES_TIMEOUT),
                    **self.pgargs
                )
                await self._postgres.connect()
            except Exception as err:
                self.logger.exception(err)
                raise
            ## getting all datasources (saved into variable)
            result = await self._fetch_datasources()
            for row in result:
                if row['params'] is None or row['credentials'] is None:
                    self.logger.warning(
                        f"DataSource Error {row['name']}: Missing Credentials."
                    )
                    continue
                # building a datasource based on driver:
                name = row['name']
                try:
                    driver = self.get_driver(row['driver'])
                except Exception as ex:  # pylint: disable=W0703
                    self.logger.exception(ex, stack_info=True)
                    continue
                try:
                    # TODO: encrypting credentials in database:
                    if row['dsn']:
                        data = {
                            "dsn": row['dsn']
                        }
                    else:
                        try:
                            data = {
                                **dict(row['params']),
                            }
                        except TypeError:
                            data = dict(row['params'])
                        for key, val in row.get('credentials', {}).items():
                            data[key] = await self.get_from_env(
                                key_name=val,
                                default=val
                            )
                        for key, val in row.get('params', {}).items():
                            data[key] = await self.get_from_env(
                                key_name=val,
                                default=val
                            )
                    DATASOURCES[name] = driver(**data)
                except (ValueError) as ex:
                    self.logger.exception(
                        ex,
                        stack_info=False
                    )
                    continue
                except ValidationError as ex:
                    self.logger.warning(
                            f"Datasource validation error: {ex} "
                            f"Error: {ex.payload}"
                    )
                    continue
        self._connected = True

    async def query_table_exists(self, connection: Callable, program: str) -> bool:
        sql = f"SELECT EXISTS ( \
                       SELECT FROM pg_catalog.pg_class c \
                       JOIN   pg_catalog.pg_namespace n ON n.oid = c.relnamespace \
                       WHERE  n.nspname = '{program}' \
                       AND    c.relname = 'tasks' \
                       AND    c.relkind = 'r');"
        row = await connection.fetchval(sql, column='exists')
        if row:
            return True
        else:
            return False

    async def dispose(self, conn: Callable = None):
        """
        dispose a connection from the pg pool.
        """
        # self.logger.debug('Disposing a Query Connection')
        if conn:
            # TODO: check if connection is from instance pg
            try:
                await self._postgres.release(conn)
            except Exception:  # pylint: disable=W0703
                await conn.close()

    async def stop(self, app: web.Application = None):
        """
        stop.
           Close and dispose all connections
        """
        try:
            if self.lazy is True:
                await self._connection.close()
            else:
                await self._postgres.wait_close(gracefully=True, timeout=10)
                # await self._postgres.close(timeout=10)
        except RuntimeError as err:
            self.logger.exception(err)
        except Exception as err:
            self.logger.exception(err)
            raise
        self._connected = False
