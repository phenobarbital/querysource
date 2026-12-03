"""
QuerySource.
QS.
Get queries from databases and other data sources.

QS uses "slugs" (named queries) to know which query need to be executed.
"""
import asyncio
import hashlib
from typing import TYPE_CHECKING

from aiohttp import web
from asyncdb.exceptions import (
    ConnectionTimeout,
    DriverError,
    NoDataFound,
    ProviderError,
    StatementError,
)
from datamodel.libs.mapping import ClassDict
from datamodel.typedefs import AttrDict

from ..connections import QueryConnection
from ..exceptions import (
    ConfigError,
    DataNotFound,
    EmptySentence,
    ParserError,
    QueryAccessDenied,
    QueryError,
    QueryException,
    RawQueryPlaceholderError,
    UserFilterDenied,
)
from ..ownership_logging import ownership_fields
from ..providers import BaseProvider
from ..semantic.exceptions import SemanticError
from ..tenant_errors import TenantError
from ..utils.cache_serialization import deserialize_cache_payload, is_parquet_payload
from ..utils.functions import check_empty
from .base import BaseQuery

if TYPE_CHECKING:
    from ..auth.principal import QSPrincipal
    from ..qsurl.plan import ResidualPlan
    from ..tenants import LoadedDefinition

# FEAT-150: with a principal, these TenantError codes collapse into
# QueryAccessDenied so "missing" and "denied" look identical.
_COLLAPSED_OWNER_ERRORS = frozenset({"query_not_found", "tenant_not_available"})


class QS(BaseQuery):
    """
    QS.

    Query multiple data-origins for Navigator.
    """
    def __init__(
            self,
            slug: str = '',
            conditions: dict = None,
            request: web.Request = None,
            loop: asyncio.AbstractEventLoop = None,
            *,
            tenant: str | None = None,
            definition: "LoadedDefinition | None" = None,
            principal: "QSPrincipal | None" = None,
            residual: "ResidualPlan | None" = None,
            **kwargs
    ):
        super().__init__(
            slug,
            conditions=conditions,
            request=request,
            loop=loop,
            tenant=tenant,
            definition=definition,
            principal=principal,
            **kwargs
        )
        if not conditions:
            conditions = {}
        self._timeout = 360000
        self._qs: BaseProvider = None
        self._query: str = None
        self._type: str = ''
        self.is_cached: bool = False
        self._residual: ResidualPlan | None = residual
        self._dwh = kwargs.pop('dwh', None)
        if 'dwh' in conditions:
            self._dwh = conditions.pop('dwh')
        # if slug:
        if slug:
            self._query = slug
            self._type = 'slug'
        elif 'query' in self.kwargs:
            self._query = kwargs.pop('query', None)
            self._driver = kwargs.pop('driver', 'db')
            self._type = 'query'
            if not self._query:
                raise ValueError(
                    'QuerySource Error: needed *slug*, *query* or *raw query* in arguments'
                )
        elif 'raw_query' in self.kwargs:
            self._query = kwargs.pop('raw_query', None)
            self.kwargs.pop('raw_query', None)
            self._driver = kwargs.pop('driver', 'db')
            self._type = 'raw'
            if not self._query:
                raise ValueError(
                    'QuerySource Error: needed *query* or a *raw_query*'
                )
        elif 'driver' in self.kwargs:
            self._driver = self.kwargs.pop('driver')
            self._type = 'driver'
            self._query = self._driver
        if not self._query:
            raise EmptySentence(
                "QS Error: Empty request."
            )
        lazy = kwargs.pop('lazy', True)
        ### Connection is always one single object (singleton)
        self.connection = QueryConnection(
            lazy=lazy,
            loop=self._loop
        )

    def __repr__(self) -> str:
        return f'<QS: {self._type}:"{self._query}" >'

    def _apply_residual(self, result):
        """Return ``result`` with ``self._residual`` applied (untouched when there is no plan).

        Raises:
            QSUrlError: kind "cost" when ``len(result)`` exceeds ``QSURL_MAX_RESIDUAL_ROWS``
                (checked before any DataFrame is built); kind "lower" from ``residual.apply``.
            DataNotFound: when the plan leaves zero rows.
        """
        if self._residual is None or self._residual.is_empty():
            return result
        from .. import conf  # read at call time: tests monkeypatch conf.QSURL_MAX_RESIDUAL_ROWS
        from ..qsurl import residual
        from ..qsurl.errors import QSUrlError
        n = len(result)
        if n > conf.QSURL_MAX_RESIDUAL_ROWS:
            raise QSUrlError(
                "cost",
                f"residual stage over {n} rows exceeds "
                f"QSURL_MAX_RESIDUAL_ROWS={conf.QSURL_MAX_RESIDUAL_ROWS}; push down a narrower filter",
            )
        out = residual.apply(result, self._residual)
        if not len(out):
            raise DataNotFound("qsurl: empty result after residual filter")
        self._logger.debug("qsurl residual applied: %s rows in", len(result))
        return out

    @staticmethod
    def _query_preview(query: object, max_chars: int = 220) -> str:
        if not isinstance(query, str):
            return str(query)
        compact = " ".join(query.split())
        digest = hashlib.sha1(compact.encode("utf-8")).hexdigest()[:10]
        if len(compact) > max_chars:
            compact = f"{compact[:max_chars]}..."
        return f"len={len(query)} sha1={digest} sql={compact}"

    @property
    def timeout(self):
        return self._timeout

    @timeout.setter
    def timeout(self, timeout: int = 3600):
        self._timeout = timeout
        return self

    def get_source(self):
        return self._qs

    async def columns(self):
        """
        columns
        Prepare the sentence and return the columns
        """
        if self._qs:
            self._columns = await self._qs.columns()
        return self._columns

    async def build_provider(self):
        """
        build_provider.
        Create a query based on a query_slug, a raw query or an Object Query.
        """
        if not self._query:
            raise EmptySentence(
                "QS Error: Cannot run with Empty Query/Sentence."
            )
        # FEAT-091: extract app + session for per-user credential resolution.
        # Both are passed to get_provider() / datasource() / default_driver().
        # When PBAC is disabled (no request, no credential_resolver), the
        # Connection methods fall back to the legacy params() path.
        _pbac_app = None
        _pbac_session = None
        if self._request is not None:
            try:
                _pbac_app = self._request.app
            except Exception:
                _pbac_app = None
            try:
                # Prefer the already-cached value written by _get_user_session().
                from querysource.handlers.abstract import _SENTINEL
                _cached = self._request.get('user_session', _SENTINEL)
                if _cached is not _SENTINEL:
                    _pbac_session = _cached
            except Exception:
                _pbac_session = None

        # FEAT-184: caller identity for per-user filtering, resolved once.
        from ..auth.user_filter import session_userinfo

        _user_principal = self._principal
        if _user_principal is None and _pbac_session is not None:
            from ..semantic.governance import principal_from_session

            _user_principal = principal_from_session(_pbac_session)
        _user_info = session_userinfo(_pbac_session)

        if self._principal is not None and self._type != 'slug':
            from ..auth._resource_types import ResourceType
            from ..auth.enforcement import enforce_principal
            await enforce_principal(
                self._principal, ResourceType.RAW_QUERY, "raw_query", "raw_query:execute",
                tenant=self._tenant_selector, logger=self._logger,
            )

        if self._type == 'slug':  # query-based provider:
            self._logger.debug(f':: QS Slug: {self._query!s}')
            if self._principal is not None:
                from ..auth._resource_types import ResourceType
                from ..auth.enforcement import enforce_principal
                await enforce_principal(
                    self._principal, ResourceType.SLUG, self._query, "slug:execute",
                    tenant=self._tenant_selector, logger=self._logger,
                )
            # Resolve tenant store and create QueryIdentity. Retrieved via
            # get_definition_repository() (TASK-720) so the registry used
            # is the one initialized on QuerySource's singleton (real
            # discovery), never an empty, never-discovered TenantRegistry.
            from querysource.tenants import QueryIdentity
            preloaded = self._preloaded_definition
            if preloaded is not None and preloaded.identity.slug == self._query:
                # FEAT-151: the tenant dispatcher already read this definition.
                loaded_def = preloaded
                self._logger.debug(f"Using pre-loaded definition for slug={self._query}")
            else:
                repo = await self.get_definition_repository()
                try:
                    store = repo.registry.resolve(self._tenant_selector)
                    identity = QueryIdentity(store=store, slug=self._query)
                    loaded_def = await repo.get(identity)
                except TenantError as ex:
                    if self._principal is not None and ex.error_code in _COLLAPSED_OWNER_ERRORS:
                        raise QueryAccessDenied() from ex
                    raise
            # Store definition identity and revision on the execution object
            self._definition_identity = loaded_def.identity
            self._definition_revision = loaded_def.revision
            self._logger.debug(
                f"Loaded definition: slug={self._query}, "
                f"identity={loaded_def.identity}, revision={loaded_def.revision}"
            )
            # Use detached runtime model for provider construction
            objquery = loaded_def.runtime
            # FEAT-184: the session is only cached on the request when the PBAC
            # gate ran. Per-user filtering must not depend on that flag.
            if (
                getattr(objquery, "user_filtering", False)
                and self._request is not None
                and _user_principal is None
                and _pbac_session is None
            ):
                from ..auth.request_gate import get_request_session
                from ..semantic.governance import principal_from_session

                _session = await get_request_session(self._request, logger=self._logger)
                _user_principal = principal_from_session(_session)
                _user_info = session_userinfo(_session)
            ### getting the connection and the provider from Slug:
            try:
                self._conn, self._provider = await self.connection.get_provider(
                    objquery, session=_pbac_session, app=_pbac_app
                )
                self._logger.notice(
                    f"Found Provider: {self._provider!s} with Connection: {self._conn!s} in {self._program}."
                )
            except (QueryException, DriverError, ProviderError) as ex:
                raise QueryException(
                    str(ex)
                ) from ex
            except Exception as ex:
                raise QueryException(
                    f"{ex}"
                ) from ex
            ### Check conditions:
            conditions = {}
            # get all information for query
            self.is_cached = objquery.is_cached
            # timeout in the cache.
            try:
                self.timeout = objquery.cache_timeout
            except (TypeError, AttributeError):
                self.timeout = 3600
            if self._conditions:
                try:
                    conditions = {**objquery.conditions, **self._conditions}
                except (AttributeError, TypeError):
                    conditions = {**self._conditions}
            else:
                if objquery.conditions:
                    conditions = {**objquery.conditions}
            ### TODO: moving build conditions from request to middleware:
            ## if self._request is not None:
            ## user = await get_session(self._request, new=False)
            # TODO: try to discovering the type of conditions
            self._logger.debug(
                f":: = SLUG {self._query}, provider: {self._provider!s}"
            )
            try:
                args = {
                    "slug": self._query,
                    "query": self._query,
                    "qstype": self._type,
                    "connection": self._conn,
                    "definition": objquery,
                    "conditions": conditions,
                    "request": self._request,
                    "loop": self._loop,
                    "principal": _user_principal,
                    "userinfo": _user_info,
                }
                self._qs = self._provider(**args)
                await self._qs.prepare_connection()
                return self
            except (RawQueryPlaceholderError, SemanticError, QueryAccessDenied, UserFilterDenied, ConfigError):
                # Operational, semantic, access and configuration errors surface
                # with their own code — re-wrapping a ConfigError would splice its
                # message (and the provider repr) into the caller's response.
                raise
            except Exception as err:
                self._logger.exception(
                    f"Cannot Initialize the provider {self._provider}, error: {err}"
                )
                raise QueryError(
                    f"Cannot Initialize the provider {self._provider}, error: {err}",
                    code=400 if isinstance(err, ParserError) else 500
                ) from err
        elif self._type in ('query', 'raw'):
            # 'query' goes through the dialect parser; 'raw' is rendered by the
            # provider's validating substitution only (no parser).
            self._logger.debug(
                f':: {self._type.capitalize()}: {self._query_preview(self._query)} for {self._driver}'
            )
            ### build manually objquery:
            objquery = AttrDict({"provider": self._driver})
            ### getting the connection and the provider from Slug:
            try:
                self._conn, self._provider = await self.connection.get_provider(
                    objquery, session=_pbac_session, app=_pbac_app
                )
            except (QueryException, DriverError) as ex:
                raise QueryError(
                    str(ex),
                    code=getattr(ex, 'code', 0) or 500
                ) from ex
            ### Check conditions:
            conditions = {}
            self.timeout = 3600
            conditions = {**self._conditions}
            self._logger.debug(f":: = Query, provider: {self._provider!s}")
            try:
                args = {
                    "slug": self._query,
                    "query": self._query,
                    "qstype": self._type,
                    "connection": self._conn,
                    "definition": None,
                    "conditions": conditions,
                    "request": self._request,
                    "loop": self._loop,
                    **self.kwargs
                }
                self._qs = self._provider(**args)
                await self._qs.prepare_connection()
                return self
            except RawQueryPlaceholderError:
                # Operational error in the query itself: surface it as-is.
                raise
            except Exception as err:
                self._logger.exception(
                    f"Cannot Initialize the provider {self._provider}, error: {err}"
                )
                raise QueryError(
                    f"Cannot Initialize the provider {self._provider}, error: {err}",
                    code=400 if isinstance(err, ParserError) else 500
                ) from err
        elif self._type == 'driver':
            ### calling an HTTP, REST or other provider:
            self._logger.debug(
                f':: Driver: {self._driver!s}, ARGS: {self.kwargs!s}'
            )
            try:
                driver = ClassDict(
                    {"provider": self._driver['driver']}
                )
                del self._driver['driver']
            except KeyError:
                self._logger.warning(
                    'QS: Missing Driver declaration on Request.'
                )
                driver = 'rest'
            try:
                self._conn, self._provider = await self.connection.get_provider(
                    driver, session=_pbac_session, app=_pbac_app
                )
            except (QueryException, DriverError) as ex:
                raise QueryException(
                    str(ex)
                ) from ex
            ### build object:
            args = {
                "slug": self._query,
                "query": self._query,
                "qstype": self._type,
                "connection": self._conn,
                "definition": None,
                "conditions": self._conditions,
                "request": self._request,
                **self._driver
            }
            try:
                self._qs = self._provider(**args)
                await self._qs.prepare_connection()
                return self
            except Exception as err:
                self._logger.exception(
                    f"Cannot Initialize Provider {self._provider}, error: {err}"
                )
                raise QueryError(
                    f"Cannot Initialize Provider {self._provider}, error: {err}",
                    code=400 if isinstance(err, ParserError) else 500
                ) from err
        else:
            raise QueryError(
                f"Invalid type of Query: {self._query}",
                code=400
            )

    def format_from_accepts(self, accepts: str) -> str:
        """
        format_from_accepts
        Format the output from accepts.

        TODO: add support for other formats.
        """
        if accepts:
            if 'json' in accepts:
                return 'iter'
            if 'xml' in accepts:
                return 'raw'
            if 'csv' in accepts:
                return 'raw'
            if 'html' in accepts:
                return 'raw'
            else:
                return 'raw'
        return None

    def accepts(self) -> str:
        """accepts

        Returns:
            str: The Mime type of the output.
        """
        if self._qs:
            return self._qs.accepts()
        return None

    async def query(self, output_format: str | None = None):
        result = []
        error = None
        self._result = []
        exists = False
        cache_key = None
        checksum = None
        if not self._qs:
            await self.build_provider()
        refresh = self._qs.refresh()
        ## check the output format of the writer:
        if not output_format:
            if accepts := self._qs.accepts():
                # get the output format from the provider:
                output_format = self.format_from_accepts(accepts)
        if output_format is not None:
            self.output_format(output_format)
        self._logger.debug(f"= Output Format: {output_format}")
        self._logger.debug(f"= Refresh status: {refresh}")
        if self.is_cached is True:
            # get the cache
            self._logger.debug('= Query Cache is Enabled =')
            checksum = self._qs.checksum()
            self._logger.debug(f"= Query Checksum is {checksum}")
            # Compose the cache key using definition identity and revision
            # (already set in build_provider for slug-based queries)
            cache_key = self.result_cache_key(checksum)
            self._logger.debug(f"= Composed Cache Key: {cache_key}")
            try:
                exists = bool(
                    await self.connection.in_cache(cache_key)
                )
                self._logger.debug(f"= Detected on Cache? {exists}")
            except (ProviderError, DriverError, RuntimeError) as err:
                self._logger.error(f'Error over caching System: {err!s}')
                self.is_cached = False
                exists = False
                result = []
        if refresh is True and exists is True:
            # we need to refresh the query and got from database
            exists = False
            error = None
            result = []
        # get this query from cache
        if self.is_cached is True and exists is True:
            # cache exists from this query
            try:
                result = await self.connection.from_cache(cache_key)
            except asyncio.TimeoutError:
                self._logger.warning(
                    'Querysource: Cache Miss due Timeout'
                )
            except (ProviderError, DriverError, RuntimeError) as err:
                self._logger.warning(
                    f'Querysource: Error getting from Cache: {err!s}'
                )
            if result:
                self._logger.debug(
                    f"Query {cache_key} was cached!"
                )
                try:
                    if is_parquet_payload(result):
                        result = deserialize_cache_payload(result)
                    else:
                        result = self._encoder.loads(result)
                except ImportError as err:
                    self._logger.warning(
                        f'Querysource: Cache deserialization failed due to missing dependency, '
                        f'treating as cache miss: {err!s}'
                    )
                    # fall through to provider fetch below
                except Exception as err:  # pylint: disable=W0703
                    self._logger.warning(
                        f'Querysource: Cache deserialization error, treating as cache miss: {err!s}'
                    )
                    # fall through to provider fetch below
                else:
                    self._result = self._apply_residual(result)
                    return await self._output_format(self._result, error)  # pylint: disable=W0150
        # getting data directly from provider instead:
        self._logger.debug('= Query from PROVIDER =')
        async with self.semaphore:  # pylint: disable=E1701
            try:
                self._logger.debug(
                    f':: Query: {self._query_preview(self._query)}'
                )
                result, error = await self._qs.query()
                duration = self.epoch_duration(self._starttime)
                if self._type == 'slug':
                    slug = self._query
                else:
                    slug = 'Query'
                # Duration of Query:
                self._logger.debug(
                    f"Slug: {slug}, duration: {duration}s"
                )
                payload = {
                    # ownership_fields() first: its own "slug" (the stored
                    # definition's slug) must never override the alias
                    # actually used for this event below.
                    **ownership_fields(self._definition_identity),
                    "slug": slug,
                    "duration": duration,
                    "started": self._starttime,
                    "ended": self._endtime,
                    "execution_id": self._execution_id,
                }
                if error:
                    payload["error"] = str(error)
                # send to influx event system:
                try:
                    loop = asyncio.get_event_loop()
                    loop.run_in_executor(
                        self._executor,
                        asyncio.run,
                        self.event_log(payload)
                    )
                    # asyncio.wrap_future(future)
                except Exception as e:
                    self._logger.warning(e)
                if error:
                    if isinstance(error, DataNotFound):
                        raise error
                    return await self._output_format(
                        self._result, error
                    )  # pylint: disable=W0150
            except ConnectionTimeout as err:
                raise self.Error(
                    f"QS: {err}",
                    exception=err,
                    code=400
                ) from err
            except (NoDataFound, DataNotFound) as err:
                raise DataNotFound(
                    f'{self._qs.__name__!s}: {err}'
                ) from err
            except (StatementError, EmptySentence) as err:
                raise QueryError(
                    f"Query Error: {err}",
                    code=400
                ) from err
            except Exception as ex:
                raise self.Error(
                    "QS unhandler Error",
                    exception=ex,
                    code=500
                ) from ex
            finally:
                try:
                    await self.connection.dispose(
                        self._conn
                    )
                except TypeError:
                    pass
            if check_empty(result):
                raise DataNotFound(
                    f'{self._qs.__name__!s} Empty Result'
                )
            self._result = result
            ## Saving into Cache:
            if self.is_cached is True and cache_key is not None:
                try:
                    self.save_cache(cache_key, result)
                except Exception:
                    pass
            self._result = self._apply_residual(self._result)
            ## returning data:
            return await self._output_format(
                self._result, error
            )  # pylint: disable=W0150

    async def close(self):
        if self._conn:
            await self.connection.dispose(
                self._conn
            )
        try:
            await self._qs.close()
        except Exception:  # pylint: disable=W0703
            pass

    async def dry_run(self):
        if not self._qs:
            await self.build_provider()
        try:
            result, error = await self._qs.dry_run()
            return [result, error]
        except Exception:  # pylint: disable=W0706
            raise
