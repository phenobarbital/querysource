"""""
Connections Manager.
"""
import asyncio
import hashlib
import json
import random
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timezone
from importlib import import_module
from typing import TYPE_CHECKING, Any, ClassVar, Optional, Union
from urllib.parse import unquote, urlsplit, urlunsplit

from asyncdb import AsyncDB
from asyncdb.exceptions import DriverError, NoDataFound, ProviderError
from datamodel import BaseModel
from datamodel.exceptions import ValidationError
from navconfig import config
from navconfig.logging import logging

from ..conf import (
    DB_IDLE_IN_TRANSACTION_TIMEOUT,
    DB_KEEPALIVE_IDLE,
    DB_MAX_WORKERS,
    DB_POOL_MAX_INACTIVE,
    DB_SESSION_TIMEOUT,
    POSTGRES_SSL,
    POSTGRES_SSL_CA,
    POSTGRES_SSL_CERT,
    POSTGRES_SSL_KEY,
    POSTGRES_TIMEOUT,
    QUERYSET_REDIS,
    asyncpg_url,
)
from ..datasources.drivers import SUPPORTED, BaseDriver
from ..db_roles import DBRole, postgres_url, role_credentials, role_dsn
from ..exceptions import ConfigError, QueryError, QueryException, SlugNotFound
from ..providers import BaseProvider

if TYPE_CHECKING:
    from ..repositories import DefinitionRepository


DATASOURCES: dict = {}
PROVIDERS: dict = {}
SLUG_CACHE: dict = {}
DRIVERS_CACHE: dict = {}
EXTERNAL_PROVIDERS = ('http', 'rest', )


#: Scope of the credential override of the last connection built in this context.
#: A ContextVar, because QueryConnection is a singleton shared by concurrent queries.
_CREDENTIAL_SCOPE: ContextVar[str | None] = ContextVar("qs_credential_scope", default=None)


class Connection:
    """
    Interface for managing database and services connections.
    """
    # Role whose PostgreSQL user the default connections use (FEAT-187); None keeps PG_*.
    db_role: ClassVar[Optional[DBRole]] = None

    pgargs: dict = {
        "min_size": 2,
        "max_inactive_timeout": DB_POOL_MAX_INACTIVE,
        "server_settings": {
            "application_name": "QS.Master",
            "client_min_messages": "notice",
            "max_parallel_workers": f"{DB_MAX_WORKERS}",
            "jit": "on",
            "effective_cache_size": "2147483647",
            "tcp_keepalives_idle": f"{DB_KEEPALIVE_IDLE}",
            "idle_in_transaction_session_timeout": f"{DB_IDLE_IN_TRANSACTION_TIMEOUT}",
            "idle_session_timeout": f"{DB_SESSION_TIMEOUT}"
        }
    }

    def __init__(self, loop: Optional[asyncio.AbstractEventLoop] = None, **kwargs):
        self._connection = None
        # Loop binding is intentionally lazy. If we are already running inside
        # an event loop (typical when constructed from a coroutine), capture
        # it. Otherwise leave it as None — callers that need it must obtain
        # the running loop themselves at the actual call site (where it is
        # safe). NEVER create a new event loop here: doing so binds asyncdb
        # objects to a loop that is not the one aiohttp will run with,
        # causing "got Future attached to a different loop" failures.
        explicit = loop or kwargs.get('loop')
        if explicit is not None:
            self._loop = explicit
        else:
            try:
                self._loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
            except RuntimeError:
                self._loop = None
        default_dsn = asyncpg_url if self.db_role is None else role_dsn(self.db_role)
        self._dsn: str = kwargs.get('dsn', default_dsn)
        self._default_driver: str = kwargs.get('driver', 'pg')
        self.logger = logging.getLogger(name='QS.Connection')
        if POSTGRES_SSL is True:
            self.pgargs['ssl'] = {
                "check_hostname": True,
                "cafile": POSTGRES_SSL_CA,
                "certfile": POSTGRES_SSL_CERT,
                "keyfile": POSTGRES_SSL_KEY,
            }

    def get_redis(self, dsn=QUERYSET_REDIS):
        ### redis connection:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = self._loop
        return AsyncDB(
            'redis',
            dsn=dsn,
            loop=loop
        )

    def set_connection(self, conn):
        self._connection = conn

    def get_connection(
        self,
        driver: str = 'pg',
        evt: asyncio.AbstractEventLoop = None,
        *,
        dsn: Optional[str] = None,
    ) -> Callable:
        """Useful for internal connections of QS; `dsn` replaces asyncpg_url when given.
        """
        if evt:
            loop = evt
        else:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError as ex:
                raise RuntimeError(
                    "get_connection must be called from a running event loop"
                ) from ex
        return AsyncDB(
            driver,
            dsn=dsn or asyncpg_url,
            loop=loop,
            timeout=int(POSTGRES_TIMEOUT),
            **self.pgargs
        )

    @property
    def default_driver_name(self) -> str:
        """Driver name of the default QS database connection."""
        return self._default_driver

    @property
    def default_dsn(self) -> str:
        """DSN of the default QS database connection."""
        return self._dsn

    def default_connection(self, driver: str = 'pg', dsn: str = None, params: dict = None):
        """Useful for internal connections of QS.
        """
        if not params:
            params = {}
        args = {}
        if driver == 'pg':
            args = {
                "timeout": int(POSTGRES_TIMEOUT),
                **self.pgargs
            }
            args['server_settings']['application_name'] = 'QS.Read'
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = self._loop
        try:
            connection = AsyncDB(
                driver,
                dsn=dsn,
                loop=loop,
                params=params,
                **args
            )
            return connection
        except Exception as ex:
            self.logger.error(
                f"Error: {ex}"
            )
            raise ConnectionError(
                f"Connection Error: {ex}"
            ) from ex

    def get_driver(self, driver) -> BaseDriver:
        """Getting a Database Driver from Datasource Drivers.
        """
        if not (drv := self.supported_drivers(driver)):
            raise ConfigError(
                f"QS: Error unsupported Driver: {driver}"
            )
        else:
            if 'driver' in drv:
                return drv['driver']
            else:
                # load dynamically
                clspath = f'querysource.datasources.drivers.{driver}'
                clsname = f'{driver}Driver'
                try:
                    _dsmodule = import_module(clspath)
                    return getattr(_dsmodule, clsname)
                except (AttributeError, ImportError) as ex:
                    raise RuntimeError(
                        f"QS: There is no Driver {driver}: {ex}"
                    ) from ex

    def supported_drivers(self, driver):  # pylint: disable=W0613
        try:
            return SUPPORTED[driver]
        except KeyError:
            return False

    async def default_driver(
        self,
        driver: str,
        session=None,
        app=None,
    ) -> Any:
        """Get a default driver connection.

        Args:
            driver: Driver name string.
            session: Optional user session for per-user credential resolution
                (FEAT-091 PBAC). When both ``session`` and ``app`` are
                provided and the driver exposes ``override_for()``, a user or
                profile override replaces the driver's credentials.
            app: Optional aiohttp Application mapping.
        """
        if not (self.supported_drivers(driver)):
            raise ConfigError(
                f"QS: Error unsupported Driver: {driver}"
            )
        self.logger.notice(
            f"Getting Default Connection for Driver {driver}"
        )
        default = None
        try:
            clspath = f'querysource.datasources.drivers.{driver}'
            if clspath in DRIVERS_CACHE:
                default = DRIVERS_CACHE[clspath]
            else:
                # load dynamically
                self.logger.notice(
                    f"Loading Driver {driver} Module: {clspath}"
                )
                try:
                    dsmodule = import_module(clspath)
                except (AttributeError, ImportError) as ex:
                    raise RuntimeError(
                        f"QS: There is no DataSource called {driver}: {ex}"
                    ) from ex
                clsname = f'{driver}_default'
                self.logger.debug(
                    f"Getting Default Connection for Driver {driver} > {clsname}"
                )
                default = getattr(dsmodule, clsname)
        except (AttributeError, ImportError) as ex:
            # No module for driver exists.
            raise RuntimeError(
                f"QS: There is no default connection for Driver {driver}: {ex}"
            ) from ex
        ### creating a connector for this driver:
        driver_type = default.driver_type
        if driver_type == 'asyncdb':
            try:
                # FEAT-187: asyncdb ignores params when it has a DSN, so the role must set the DSN.
                dsn, conn_params, scope = self._connection_args(
                    default, session, app, default=True
                )
                _CREDENTIAL_SCOPE.set(scope)
                if driver == 'pg' and self.db_role is not None and scope is None:
                    credentials = role_credentials(self.db_role)
                    if credentials is not None:
                        return driver_type, AsyncDB(
                            default.driver,
                            dsn=credentials.dsn,
                            params=credentials.params()
                        )
                return driver_type, AsyncDB(
                    default.driver,
                    dsn=dsn,
                    params=conn_params
                )
            except (DriverError, ProviderError) as ex:
                raise QueryException(
                    f"Error creating AsyncDB instance: {ex}"
                ) from ex
        elif driver_type == 'external':
            ## returning -as-is- for use internal by provider
            return driver_type, default
        else:
            ## Other Components.
            return None

    async def get_provider(self, entry: dict, session=None, app=None):
        """
        Getting a connection from Provider.

        Args:
            entry: Provider entry dict (must have a ``provider`` attribute).
            session: Optional user session for per-user credential resolution
                (FEAT-091 PBAC).
            app: Optional aiohttp Application mapping.
        """
        _CREDENTIAL_SCOPE.set(None)
        try:
            provider = entry.provider
        except (TypeError, KeyError):
            provider = 'db'
        if provider == 'db':  # default DB connection for Postgres
            _provider = self.load_provider('db')
            conn = self.default_connection(
                driver=self._default_driver, dsn=self._dsn
            )
            # conn = await self._postgres.acquire()
            return [conn, _provider]
        elif provider == 'semantic':
            # FEAT-175: the semantic provider resolves its own datasource.
            _provider = self.load_provider('semantic')
            conn = None
            if self.db_role is not None:
                # Used only when the model names no datasource.
                conn = self.default_connection(driver=self._default_driver, dsn=self._dsn)
            return [conn, _provider]
        elif provider in EXTERNAL_PROVIDERS:
            _provider = self.load_provider(provider)
            ## TODO: return a QS Provider for REST/External operations
            return [None, _provider]
        if (await self.get_datasource(provider)):
            source, conn = await self.datasource(provider, session=session, app=app)
            ### get provider from datasource type:
            provider = source.driver
            _provider = self.load_provider(provider)
            ## getting the provider of datasource:
            return [conn, _provider]
        else:
            _provider = self.load_provider(provider)
            # can we use a default driver?
            try:
                _, conn = await self.default_driver(provider, session=session, app=app)
            except (AttributeError, TypeError, ValueError) as ex:
                print(ex)
                conn = None
            return [conn, _provider]

    async def get_from_env(
        self,
        key_name: str,
        default: Optional[Union[str, None]] = None
    ) -> str:
        """
        Getting a value from the environment.
        """
        try:
            return config.get(key_name, fallback=default)
        except (AttributeError, TypeError, KeyError):
            return default

    async def get_datasource(self, name: str):
        try:
            return DATASOURCES[name]
        except KeyError:
            pass
        # getting from database directly:
        db = self.get_connection(driver='pg', dsn=role_dsn(DBRole.DATASOURCES, fallback=asyncpg_url))
        async with await db.connection() as conn:
            sql = "SELECT * FROM public.datasources WHERE name = $1"
            row, error = await conn.queryrow(sql, name)
            if error:
                self.logger.warning(f'DS Error: {error}')
                return False
            try:
                driver = self.get_driver(row['driver'])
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
                # creating a drv object:
                drv = driver(**data)
            except TypeError:
                # driver doesn't exists:
                return False
            except Exception as ex:  # pylint: disable=W0703
                self.logger.error(ex)
                return False
            try:
                DATASOURCES[name] = drv
                return DATASOURCES[name]
            except TypeError:
                # Datasources as variable doesn't exists
                if drv:
                    return drv
                return False
            except Exception as ex:  # pylint: disable=W0703
                self.logger.error(ex)
                return False

    def load_provider(self, provider: str) -> BaseProvider:
        """
        Dynamically load a defined Provider.
        """
        if provider in PROVIDERS:
            return PROVIDERS[provider]
        else:
            # Get provider from first time, save it into PROVIDERS dict.
            srcname = f'{provider!s}Provider'
            classpath = f'querysource.providers.{provider}'
            try:
                cls = import_module(classpath, package=srcname)
                obj = getattr(cls, srcname)
                PROVIDERS[provider] = obj
                return obj
            except ImportError as ex:
                raise QueryException(
                    f"Error: No QuerySource Provider {provider} was found: {ex}"
                ) from ex

    async def datasource(self, name: str = 'default', session=None, app=None):
        """Return (source_driver, AsyncDB_connection) for a named datasource.

        Args:
            name: Datasource name as registered in DATASOURCES.
            session: Optional user session for per-user credential resolution
                (FEAT-091 PBAC).
            app: Optional aiohttp Application mapping.
        """
        try:
            source = DATASOURCES[name]
        except KeyError as exc:
            # Datasource is not registered: raise a meaningful error instead of
            # returning a bare ``None``. Callers unpack the result as
            # ``(source, db)``; returning ``None`` produced the cryptic
            # "cannot unpack non-iterable NoneType object" 500 error.
            raise QueryError(
                f"Datasource '{name}' not found",
                code=404
            ) from exc
        if source.driver_type == 'asyncdb':
            ### making an AsyncDB connection:
            # TODO: adding support for other drivers
            driver = source.driver
            try:
                dsn, conn_params, scope = self._connection_args(
                    source, session, app, default=False
                )
                _CREDENTIAL_SCOPE.set(scope)
                return source, AsyncDB(
                    driver,
                    dsn=dsn,
                    params=conn_params
                )
            except (DriverError, ProviderError) as ex:
                raise QueryException(
                    f"Error creating AsyncDB instance: {ex}"
                ) from ex
        else:
            raise QueryError(
                f'Invalid Datasource type {source.driver_type} for {name}',
                code=500
            )

    def _connection_args(
        self,
        source: BaseDriver,
        session: Any,
        app: Any,
        *,
        default: bool,
    ) -> tuple[str | None, dict, str | None]:
        """Return the DSN, parameters and credential scope for a driver object.

        Args:
            source: Driver object of the connection.
            session: Caller's session, or None.
            app: aiohttp application, or None.
            default: True for the driver's default connection. Named
                datasources may change users but never their destination.
        """
        override = None
        if session is not None and app is not None and hasattr(source, "override_for"):
            override = source.override_for(session, app)

        params = source.params()
        if override is None:
            return source.dsn, params, None

        if not default:
            destination = None
            if isinstance(source.dsn, str) and source.dsn:
                try:
                    parts = urlsplit(source.dsn)
                    destination = (parts.hostname, parts.port, unquote(parts.path.lstrip("/")))
                except ValueError:
                    destination = None
            if destination is None:
                destination = (
                    params.get("host"),
                    params.get("port"),
                    params.get("database"),
                )
            if tuple(map(str, destination)) != tuple(map(str, (
                override.host,
                override.port,
                override.database,
            ))):
                self.logger.warning(
                    "Credential override ignored for named datasource: destination differs"
                )
                return source.dsn, params, None

        dsn = postgres_url(
            "postgres", override.user, override.password, override.host, override.port, override.database
        )
        # On the same destination only the credentials change: keep the DSN options (sslmode, ...).
        if isinstance(source.dsn, str) and source.dsn.startswith(("postgres://", "postgresql://")):
            try:
                parts = urlsplit(source.dsn)
                if (parts.hostname, str(parts.port), unquote(parts.path.lstrip("/"))) == (
                    str(override.host), str(override.port), str(override.database)
                ):
                    userinfo = urlsplit(dsn).netloc.rpartition("@")[0]
                    netloc = f"{userinfo}@{parts.netloc.rpartition('@')[2]}"
                    dsn = urlunsplit(parts._replace(netloc=netloc))
            except ValueError:
                pass
        params = {
            "host": override.host,
            "port": override.port,
            "username": override.user,
            "password": override.password,
            "database": override.database,
        }
        scope_data = json.dumps(
            [override.host, override.port, override.database, override.user],
            separators=(",", ":"),
        )
        scope = hashlib.sha256(scope_data.encode("utf-8")).hexdigest()
        return dsn, params, scope

    def last_credential_scope(self) -> str | None:
        """Return the override scope of the last connection built in this context.

        Set by ``get_provider``, ``datasource`` and ``default_driver``; None
        when that connection uses no user or profile override.
        """
        return _CREDENTIAL_SCOPE.get()

    async def get_definition_repository(self) -> "DefinitionRepository":
        """Get registry and a loop-local definition repository.

        Obtains the ``QuerySource`` singleton snapshot lazily (imported
        inside the method body) to avoid the services/connections import
        cycle: ``services`` imports ``connections``, which imports this
        module, so this module cannot import ``services`` at module load
        time. Repository construction is cheap/stateless (no I/O); the
        connection factory itself binds to the calling loop on first use.
        """
        from ..repositories import DefinitionRepository
        from ..services import QuerySource

        qs = QuerySource()
        registry = await qs.initialize_tenants()
        return DefinitionRepository(
            registry=registry,
            connection_factory=qs.connection.definition_connection,
        )

    async def get_query_slug(
        self,
        slug: str,
        evt: asyncio.AbstractEventLoop = None,
        max_retries: int = 3,
        *,
        tenant: str | None = None
    ) -> BaseModel:
        """Delegate to repository; return compatible detached runtime definition.

        ``evt`` is preserved for signature compatibility with existing
        callers; the repository's connection factory already binds to the
        loop this coroutine is actually running on (AC-5), which is the
        loop a caller passing an explicit ``evt`` would be running the
        awaited coroutine on in every realistic usage of this parameter.

        Raises:
            SlugNotFound: If the tenant or query slug is not available.
            TenantError: If the tenant definition store remains unavailable.
            QueryException: If a driver error remains after all retries.
        """
        from ..tenant_errors import TenantError
        from ..tenants import QueryIdentity

        attempt = 0
        while attempt < max_retries:
            try:
                repo = await self.get_definition_repository()
                store = repo.registry.resolve(tenant)
                identity = QueryIdentity(store=store, slug=slug)
                self.logger.notice(
                    f'::: Getting Slug {slug} from {store.schema}.{store.table}'
                )
                loaded = await repo.get(identity)
                # FEAT-151 (code review): populate identity/revision on the
                # calling executor (e.g. MultiQS's own top-level slug via
                # get_slug()) the same way QS.build_provider()'s repository
                # path already does, without widening this method's return
                # contract (still `BaseModel`, every other caller unaffected)
                # or requiring a second repository read.
                if hasattr(self, "_definition_identity"):
                    self._definition_identity = loaded.identity
                if hasattr(self, "_definition_revision"):
                    self._definition_revision = loaded.revision
                return loaded.runtime
            except (TenantError, DriverError) as ex:
                if isinstance(ex, TenantError) and ex.code != 503:
                    # Owner resolution/lookup failure (unknown tenant, missing
                    # slug): an expected 404-style condition for this
                    # compatibility layer, never a fallback query.
                    raise SlugNotFound(
                        f'Slug not Found {slug!s}' if ex.error_code == "query_not_found"
                        else str(ex)
                    ) from None
                if attempt < max_retries - 1:
                    # Exponential backoff with jitter
                    delay = (2 ** attempt) + random.uniform(0, 1)
                    self.logger.warning(
                        f"Attempt {attempt + 1} failed, retrying in {delay:.2f} seconds..."
                    )
                    await asyncio.sleep(delay)
                    attempt += 1
                elif isinstance(ex, TenantError):
                    # A store outage is not a missing slug: callers answer 503.
                    raise
                else:
                    raise QueryException(
                        f"DB Error getting Slug: {ex} after {max_retries} attempts"
                    ) from ex
            except ValidationError as ex:
                raise SlugNotFound(
                    f'Invalid Slug Data {slug!s}: {ex}'
                ) from ex
            except NoDataFound:
                # Slug simply does not exist: this is an expected 404-style
                # condition, not an internal failure. Break the exception chain
                # with ``from None`` so the verbose asyncdb ``NoDataFound``
                # traceback does not bury the meaningful ``SlugNotFound`` error.
                raise SlugNotFound(
                    f'Slug not Found {slug!s}'
                ) from None
            except Exception as ex:
                raise QueryException(
                    f"Error getting Slug: {ex}"
                ) from ex

    async def get_slug(
        self,
        slug: str,
        program: str = None,
        evt: asyncio.AbstractEventLoop = None,
        *,
        tenant: str | None = None
    ):
        """Preserve program argument; only tenant selects ownership.

        ``program`` was never used to select a schema in the existing
        implementation (verified: the prior body ignored it entirely) —
        it remains a compatibility argument only.
        """
        start = datetime.now(timezone.utc)
        obj = await self.get_query_slug(slug, evt=evt, tenant=tenant)
        exec_time = (datetime.now(timezone.utc) - start).total_seconds()
        self.logger.debug(
            f"Getting Slug, Execution Time: {exec_time:.3f}ms\n"
        )
        if obj is None:
            raise SlugNotFound(
                f'Slug \'{slug}\' not found'
            )
        else:
            return obj
