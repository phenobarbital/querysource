import asyncio
import warnings
from collections.abc import Callable, Sequence
from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules
from typing import TYPE_CHECKING, Any

from tqdm import tqdm

try:
    import gensim.downloader as api
except ImportError:
    api = None
from aiohttp import web
from datamodel.typedefs import Singleton
from navconfig.logging import logging
from navigator.applications.base import BaseApplication
from navigator.types import WebApp

# QS
from .datasources.handlers import DatasourceDrivers, DatasourceView
from .handlers import (
    LoggingService,
    ODataService,
    QSUrlService,
    QueryDescribe,
    QueryExecutor,
    QueryHandler,
    QueryManager,
    QueryService,
    SemanticCatalog,
    VariablesService,
)
from .template import TemplateParser

try:
    from settings.settings import QUERYSOURCE_FILTERS, QUERYSOURCE_VARIABLES
except ImportError:
    QUERYSOURCE_FILTERS = {}
    QUERYSOURCE_VARIABLES = {}

from .auth import setup_pbac
from .conf import (
    ENABLE_QS_SCHEDULER,
    GENSIM_DATA_DIR,
    ODATA_ENABLED,
    QS_AIRTABLE_OAUTH_ENABLED,  # added (FEAT-096)
    QS_PBAC_CACHE_TTL,
    QS_PBAC_ENABLED,
    QS_PBAC_STRICT_BOOT,
    QS_POLICY_PATH,
    USE_VECTORS,
    validate_odata_settings,
    vector_models,
)
from .connections import QueryConnection
from .interfaces.connections import PROVIDERS
from .odata.credentials import odata_challenge_middleware
from .parsers import QS_FILTERS, QS_VARIABLES
from .queries.query_log import query_middleware

if TYPE_CHECKING:
    from .repositories import DefinitionRepository
    from .tenants import TenantRegistry

# Sentinel distinguishing "tenant_allowlist not passed" from "explicitly
# passed None" (None means unrestricted, per spec §2 None/empty/exact
# semantics) — an internal, bare ``QuerySource()`` lookup (e.g. from
# ``Connection.get_definition_repository()``) must never be treated as an
# incompatible reinitialization attempt just because it omits the kwarg.
_UNSET = object()

class QuerySource(metaclass=Singleton):
    """QuerySource.

    QuerySource is an Application (based on aiohttp)
    to processing data with different kind of Data Providers.
    We are already to work with:
    - Database providers (RDBMS using a SQLParser)
    - noSQL Providers (like Mongo or Cassandra)
    - HTTP Providers (scrappers)
    - RESTful Provider (getting data from RESTful APIs)
    - Hypertext-Queries: making queries directly in the URL.
    - GrapQL Provider (minimal support for making graphQL queries to different backends - using datasources -)
    """
    jupyter_process = None

    def __init__(self, *, tenant_allowlist: Sequence[str] | None = _UNSET, **kwargs: Any) -> None:
        if hasattr(self, '__initialized__') and self.__initialized__ is True:
            # Already initialized: an explicit, differing tenant_allowlist
            # is an incompatible reinitialization attempt and must not
            # silently broaden or narrow access. Omitting the kwarg (the
            # _UNSET sentinel) is always compatible — most callers (e.g.
            # Connection.get_definition_repository()) grab the existing
            # singleton with a bare QuerySource().
            if tenant_allowlist is not _UNSET and tenant_allowlist != self._tenant_allowlist:
                raise ValueError(
                    "Incompatible QuerySource reinitialization: tenant_allowlist "
                    "was frozen at first construction and cannot be changed."
                )
            return
        # Freeze ownership configuration before anything else can read it.
        self._tenant_allowlist: Sequence[str] | None = (
            None if tenant_allowlist is _UNSET else tenant_allowlist
        )
        self._tenant_registry: TenantRegistry | None = None
        self._definition_repository: DefinitionRepository | None = None
        self._tenant_init_lock = asyncio.Lock()
        self.lazy: bool = kwargs.get('lazy', False)
        # Deprecated: passing loop= is no longer needed. We capture the running
        # loop lazily — first inside __init__ if we happen to be in async
        # context, otherwise inside qs_start (the aiohttp on_startup hook).
        # This avoids binding asyncdb pools to a loop that is not the one
        # aiohttp will run with.
        if kwargs.get('loop') is not None:
            warnings.warn(
                "QuerySource(loop=...) is deprecated since 4.2.0 and will be "
                "removed in 5.4.0; the loop is captured automatically from "
                "the running event loop.",
                DeprecationWarning,
                stacklevel=2,
            )
        try:
            self._loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None
        ### Connection Object:
        self.connection = QueryConnection(lazy=self.lazy)
        ### Loading all providers when started:
        path = Path(__file__).parent.joinpath('providers')
        for (_, name, ispkg) in iter_modules([str(path)]):
            if name != 'abstract' and not ispkg:
                cls = self.connection.load_provider(name)
                PROVIDERS[name] = cls
        for name, fn in QUERYSOURCE_FILTERS.items():
            if func := self.load_library(fn):
                QS_FILTERS[name] = func
        for name, fn in QUERYSOURCE_VARIABLES.items():
            if func := self.load_library(fn):
                QS_VARIABLES[name] = func

    def setup(self, app: web.Application) -> web.Application:
        if isinstance(app, BaseApplication):  # migrate to BaseApplication (on types)
            self.app = app.get_app()
        elif isinstance(app, WebApp):
            self.app = app  # register the app into the Extension
        # register the Connection Object:
        self.connection.setup(app=app)
        ## Start the template System
        tpl = TemplateParser()
        tpl.setup(app=app)

        # ── FEAT-091: PBAC bootstrap ──────────────────────────────────────
        # Runs after connection and template setup, before route registration.
        # setup_pbac() is idempotent: safe if setup() is called more than once.
        _svc_logger = logging.getLogger("querysource.services")
        if QS_PBAC_ENABLED:
            _pdp, _evaluator, _guardian = setup_pbac(
                self.app,
                policy_dir=QS_POLICY_PATH,
                cache_ttl=QS_PBAC_CACHE_TTL,
            )
            if _guardian is not None:
                _svc_logger.info(
                    "QS PBAC enabled (policy_dir=%s, cache_ttl=%ds)",
                    QS_POLICY_PATH, QS_PBAC_CACHE_TTL,
                )
            else:
                _msg = (
                    "QS_PBAC_ENABLED=True but PBAC bootstrap returned None. "
                    "Policy enforcement is OFF for this process. "
                    "Check QS_POLICY_PATH and navigator-auth installation."
                )
                if QS_PBAC_STRICT_BOOT:
                    raise RuntimeError(_msg)
                _svc_logger.warning(_msg)
        else:
            _svc_logger.debug("QS PBAC disabled (QS_PBAC_ENABLED=False)")
        # ──────────────────────────────────────────────────────────────────

        ## making the registration of handlers (services and managers)
        qs = QueryService()
        routes = []
        ## user-interface to run queries:
        r = self.app.router.add_get('/api/v2/services/queries', qs.run_queries, allow_head=True)
        routes.append(r)
        # named-queries
        r = self.app.router.add_get('/api/v2/test/queries/{slug}', qs.test_slug, allow_head=True)
        routes.append(r)
        r = self.app.router.add_post('/api/v2/test/queries/{slug}', qs.test_slug)
        routes.append(r)
        ## Test query without saving (also: running)
        r = self.app.router.add_post('/api/v2/test/queries', qs.run_query)
        routes.append(r)
        r = self.app.router.add_get('/api/v2/services/queries/{slug}', qs.query, allow_head=False)
        routes.append(r)
        r = self.app.router.add_post('/api/v2/services/queries/{slug}', qs.query)
        routes.append(r)
        # get columns:
        r = self.app.router.add_patch('/api/v2/services/queries/{slug}', qs.columns)
        routes.append(r)
        # get columns but via HEAD:
        r = self.app.router.add_head('/api/v2/services/queries/{slug}', qs.get_columns)
        routes.append(r)

        ## qsurl (FEAT-152): HTSQL-style URL dialect, whole query in the path or <slug>?q=<rest>
        qsurl = QSUrlService()
        r = self.app.router.add_get('/api/v1/services/qsurl/{path:.*}', qsurl.query, allow_head=False)
        routes.append(r)

        ## OData v4 for Power BI (FEAT-188); register literal $metadata before the dynamic route.
        odata = None
        if ODATA_ENABLED:
            validate_odata_settings()
            odata = ODataService()
            entity_set = odata.entity_set
            for path, handler in (
                ("/odata", odata.service_document),
                ("/odata/", odata.service_document),
                ("/odata/$metadata", odata.metadata),
                ("/odata/{entity_set}/$count", odata.count),
                ("/odata/{entity_set}", entity_set),
            ):
                routes.append(self.app.router.add_get(path, handler, allow_head=False))

        ### Query Executor:
        executor = QueryExecutor()
        r = self.app.router.add_post('/api/v1/queries/test', executor.dry_run)
        routes.append(r)
        r = self.app.router.add_post('/api/v1/queries/run', executor.query)
        routes.append(r)
        # Driver-agnostic schema introspection (tables + lazy columns):
        r = self.app.router.add_post('/api/v1/queries/schema', executor.schema)
        routes.append(r)

        ### Describe API (FEAT-148): read-only slug discovery.
        dh = QueryDescribe()
        r = self.app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/queries/vocabulary', dh.vocabulary)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/queries/{slug}/columns', dh.columns)
        routes.append(r)

        ### Tenant describe routes (FEAT-148 TASK-743): per-tenant read-only slug discovery.
        # Registered after legacy routes, before FEAT-147 tenant execution routes (see AC18).
        r = self.app.router.add_get('/api/v1/{tenant}/queries/describe', dh.describe_list, allow_head=True)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/{tenant}/queries/{slug}/describe', dh.describe)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/{tenant}/queries/{slug}/columns', dh.columns)
        routes.append(r)

        ### Semantic catalog (FEAT-175): metrics/dimensions with per-field grants.
        sc = SemanticCatalog()
        r = self.app.router.add_get('/api/v1/semantic/{slug}/catalog', sc.catalog)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/{tenant}/semantic/{slug}/catalog', sc.catalog)
        routes.append(r)

        ### Logging Service:
        lg = LoggingService()
        r = self.app.router.add_get('/api/v1/qs/audit_log', lg.audit_log)
        routes.append(r)
        # DEPRECATED: redirect old un-namespaced path → new /qs/ path (307 Temporary)
        async def _redirect_audit_log(request: web.Request) -> web.Response:
            qs = f'?{request.query_string}' if request.query_string else ''
            raise web.HTTPTemporaryRedirect(f'/api/v1/qs/audit_log{qs}')
        r = self.app.router.add_get('/api/v1/audit_log', _redirect_audit_log)
        routes.append(r)

        ### Query store catalog and synchronous move (FEAT-176) ###
        # Registered BEFORE the Query Manager: ``queries{meta:\:?.*}`` would shadow the move route.
        from .handlers.query_moves import QueryMoveView
        from .handlers.query_stores import QueryStoreCatalog
        r = self.app.router.add_get('/api/v1/management/query-stores', QueryStoreCatalog().list)
        routes.append(r)
        r = self.app.router.add_route('POST', r'/api/v1/management/queries/{slug}/move', QueryMoveView)
        routes.append(r)

        ### Query Manager ###
        r = self.app.router.add_view(
            r'/api/v1/management/queries/{slug}', QueryManager
        )
        routes.append(r)
        r = self.app.router.add_view(
            r'/api/v1/management/queries{meta:\:?.*}', QueryManager
        )
        routes.append(r)

        ## Multi-Query:
        from .handlers import TenantQueryHandler
        th = TenantQueryHandler()
        mq = QueryHandler()
        r = self.app.router.add_post(
            r'/api/v3/queries/{slug}{meta:\:?.*}',
            th.stored_multi_query
        )
        routes.append(r)
        r = self.app.router.add_get(
            r'/api/v3/queries/{slug}{meta:\:?.*}',
            th.stored_multi_query,
            allow_head=False
        )
        routes.append(r)
        r = self.app.router.add_post(
            r'/api/v3/queries{meta:\:?.*}',
            mq.query
        )
        routes.append(r)
        r = self.app.router.add_head(
            r'/api/v3/queries{meta:\:?.*}',
            mq.columns
        )
        routes.append(r)
        r = self.app.router.add_head(
            r'/api/v3/queries/{slug}{meta:\:?.*}',
            mq.columns
        )
        routes.append(r)

        ## Component Documentation:
        from .handlers.components import ComponentHandler
        ch = ComponentHandler()
        r = self.app.router.add_get(
            r'/api/v3/qs/components',
            ch.list_components
        )
        routes.append(r)
        r = self.app.router.add_post(
            r'/api/v3/qs/validate',
            ch.validate_pipeline
        )
        routes.append(r)

        # ── Airtable OAuth integration (FEAT-096) — gated by env flag ────────
        if QS_AIRTABLE_OAUTH_ENABLED:
            from .handlers.integrations.airtable import (
                AirtableCallbackView,
                AirtableConnectView,
            )
            _airtable_connect = AirtableConnectView()
            _airtable_callback = AirtableCallbackView()
            r = self.app.router.add_get(
                '/api/v1/qs/integrations/airtable/connect',
                _airtable_connect.get,
            )
            routes.append(r)
            r = self.app.router.add_get(
                '/api/v1/qs/integrations/airtable/callback',
                _airtable_callback.get,
            )
            routes.append(r)
            _svc_logger = logging.getLogger("querysource.services")
            _svc_logger.info(
                "Airtable OAuth routes registered (QS_AIRTABLE_OAUTH_ENABLED=True)"
            )

        # querying directly to drivers
        # self.app.router.add_get('/api/v2/queries/{driver}/{method}', qs.query)
        # self.app.router.add_post('/api/v2/queries/{driver}/{method}', qs.query)
        r = self.app.router.add_get('/api/v2/queries/{driver}/{source}/{attribute}', qs.query, allow_head=True)
        routes.append(r)
        r = self.app.router.add_post('/api/v2/queries/{driver}/{source}/{attribute}', qs.query)
        routes.append(r)
        # with in-url parameters:
        r = self.app.router.add_get('/api/v2/queries/{driver}/{source}/{attribute}/{var:.*}', qs.query, allow_head=True)
        routes.append(r)
        r = self.app.router.add_post('/api/v2/queries/{driver}/{source}/{attribute}/{var:.*}', qs.query)
        routes.append(r)

        ## Datasource Support
        ds = DatasourceDrivers()  # Support for Driver management.
        r = self.app.router.add_get('/api/v1/datasources/drivers/list', ds.supported_drivers)
        routes.append(r)
        r = self.app.router.add_get('/api/v1/datasources/driver/{driver}', ds.get_driver)
        routes.append(r)
        r = self.app.router.add_post('/api/v1/datasources/driver/{driver}', ds.check_credentials)
        routes.append(r)
        r = self.app.router.add_put('/api/v1/datasources/driver/{driver}', ds.test_connection)
        routes.append(r)
        ## managing datasources:
        r = self.app.router.add_view('/api/v1/datasources', DatasourceView)
        routes.append(r)
        r = self.app.router.add_view('/api/v1/datasources/{filter}', DatasourceView)
        routes.append(r)
        ### add or modify datasources:
        r = self.app.router.add_view('/api/v1/datasource', DatasourceView)
        routes.append(r)
        r = self.app.router.add_view('/api/v1/datasource/{source}', DatasourceView)
        routes.append(r)

        ### Getting the QuerySource Extensions
        ### Getting the QuerySource variables
        # PROGRAM Variables
        self.app.router.add_view("/api/v2/qs/variables", VariablesService)
        self.app.router.add_route(
            "*", "/api/v2/services/variables", VariablesService
        )
        self.app.router.add_view("/api/v2/qs/variables/{program}", VariablesService)
        self.app.router.add_view(
            "/api/v2/qs/variables/{program}/{variable}", VariablesService
        )
        # DEPRECATED: redirect old un-namespaced paths → new /qs/ paths (307 Temporary)
        async def _redirect_variables(request: web.Request) -> web.Response:
            new_path = request.path.replace('/api/v2/variables', '/api/v2/qs/variables', 1)
            qs = f'?{request.query_string}' if request.query_string else ''
            raise web.HTTPTemporaryRedirect(f'{new_path}{qs}')
        self.app.router.add_route("*", "/api/v2/variables", _redirect_variables)
        self.app.router.add_route("*", "/api/v2/variables/{program}", _redirect_variables)
        self.app.router.add_route(
            "*", "/api/v2/variables/{program}/{variable}", _redirect_variables
        )

        ### Tenant execution/inspection routes (FEAT-147).
        # Registered last, after every fixed-literal route above (management,
        # datasources, qs/variables, v2/v3 multi-query, component docs,
        # Airtable OAuth) — aiohttp's UrlDispatcher resolves routes in
        # registration order, so /api/v1/{tenant}/... never shadows a
        # reserved literal first segment like "management"/"datasources"/
        # "qs" (AC-4 "legacy routes take precedence" /
        # "reserve management tenant routing... against raw routes").
        # Reserve the literal service route before the generic tenant dispatcher.
        routes.append(self.app.router.add_get("/api/v1/service/queries/{slug}", th.service_query, allow_head=False))
        routes.append(self.app.router.add_post("/api/v1/service/queries/{slug}", th.service_query))
        r = self.app.router.add_get("/api/v1/{tenant}/queries/", th.list)
        routes.append(r)
        r = self.app.router.add_post("/api/v1/{tenant}/queries/", th.query)
        routes.append(r)
        r = self.app.router.add_get("/api/v1/{tenant}/queries", th.list)
        routes.append(r)
        r = self.app.router.add_post("/api/v1/{tenant}/queries", th.query)
        routes.append(r)
        r = self.app.router.add_get(
            "/api/v1/{tenant}/queries/{slug}", th.query, allow_head=False
        )
        routes.append(r)
        r = self.app.router.add_post("/api/v1/{tenant}/queries/{slug}", th.query)
        routes.append(r)
        r = self.app.router.add_head("/api/v1/{tenant}/queries/{slug}", th.columns)
        routes.append(r)
        r = self.app.router.add_patch("/api/v1/{tenant}/queries/{slug}", th.columns)
        routes.append(r)
        r = self.app.router.add_get(
            "/api/v1/{tenant}/queries/{slug}/test", th.test_slug
        )
        routes.append(r)
        r = self.app.router.add_post(
            "/api/v1/{tenant}/queries/{slug}/test", th.test_slug
        )
        routes.append(r)
        # Alias: /api/v1/queries/{schema}/{slug} → same tenant handler.
        # Registered after the legacy /api/v1/queries/{slug}/describe|columns
        # routes (same static prefix), so those keep precedence.
        r = self.app.router.add_get(
            "/api/v1/queries/{tenant}/{slug}", th.query, allow_head=False
        )
        routes.append(r)
        r = self.app.router.add_post("/api/v1/queries/{tenant}/{slug}", th.query)
        routes.append(r)
        r = self.app.router.add_head("/api/v1/queries/{tenant}/{slug}", th.columns)
        routes.append(r)
        r = self.app.router.add_patch("/api/v1/queries/{tenant}/{slug}", th.columns)
        routes.append(r)
        r = self.app.router.add_get(
            "/api/v1/queries/{tenant}/{slug}/test", th.test_slug
        )
        routes.append(r)
        r = self.app.router.add_post(
            "/api/v1/queries/{tenant}/{slug}/test", th.test_slug
        )
        routes.append(r)

        self.app.middlewares.append(query_middleware({
            th.service_query: "service",
            th.query: "tenant",
            th.test_slug: "test",
            qs.query: "query",
            qs.test_slug: "test",
            qs.run_query: "raw",
            qsurl.query: "qsurl",
            executor.query: "executor",
            executor.dry_run: "dry_run",
            th.stored_multi_query: "multi",
            mq.query: "multi",
        }))

        if odata is not None:
            # Audit wraps the challenge, which runs before navigator-auth.
            self.app.middlewares.insert(0, odata_challenge_middleware)
            self.app.middlewares.insert(0, query_middleware({entity_set: "odata"}))

        ### Startup Event for QuerySource:
        self.app.on_startup.append(
            self.qs_start
        )
        self.app.on_shutdown.append(
            self.qs_stop
        )
        # QSScheduler (conditional — gated by ENABLE_QS_SCHEDULER)
        if ENABLE_QS_SCHEDULER:
            from .scheduler import QSScheduler
            self._scheduler = QSScheduler()
            self._scheduler.setup(self.app)
            from .handlers.scheduler import SchedulerJobsView
            r = self.app.router.add_view(
                '/api/v1/qs/scheduler/jobs', SchedulerJobsView
            )
            routes.append(r)
            r = self.app.router.add_view(
                '/api/v1/qs/scheduler/jobs/{job_id}', SchedulerJobsView
            )
            routes.append(r)
            from .handlers.scheduler import SchedulerRunNowView, SchedulerRunsView

            for path, view in (
                ("/api/v1/qs/scheduler/runs", SchedulerRunsView),
                ("/api/v1/qs/scheduler/runs/{run_id}", SchedulerRunsView),
                ("/api/v1/qs/scheduler/jobs/{job_id}/runs", SchedulerRunsView),
                ("/api/v1/qs/scheduler/jobs/{job_id}/run", SchedulerRunNowView),
            ):
                r = self.app.router.add_view(path, view)
                routes.append(r)

        # Loading Vector Models at Startup:
        if USE_VECTORS and api:
            # overriding
            api.BASE_DIR = str(GENSIM_DATA_DIR)
            self.app['vector_models'] = {}
            print("Loading Vector Models: ", USE_VECTORS)
            for model in tqdm(vector_models, desc="Loading Gensim models"):
                try:
                    vc = api.load(model)
                    self.app['vector_models'][model] = vc
                except Exception as err:
                    logging.error(f"Cannot load model {model}: {err}")
        return self.app

    def event_loop(self):
        if self._loop is not None:
            return self._loop
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            return None

    def load_library(self, function: str) -> Callable:
        classpath, fn = function.rsplit('.', 1)
        func = None
        try:
            mdl = import_module(classpath, package=classpath)
            func = getattr(mdl, fn)
        except (ImportError, AttributeError) as err:
            logging.exception(
                f"Cannot load Function {fn} from package: {classpath}: {err}",
                stack_info=False
            )
        return func

    async def initialize_tenants(self) -> "TenantRegistry":
        """Idempotently initialize on the current loop for HTTP or Python use.

        Safe under concurrent callers: the check-then-discover-then-set
        sequence is guarded by an asyncio.Lock so two coroutines racing to
        initialize (e.g. an HTTP request and a lazy programmatic caller)
        never both scan the catalog.
        """
        if self._tenant_registry is not None:
            return self._tenant_registry
        async with self._tenant_init_lock:
            if self._tenant_registry is not None:
                return self._tenant_registry
            from .repositories import DefinitionRepository
            from .tenants import TenantRegistry
            registry = TenantRegistry()
            async with await self.connection.definition_connection() as conn:
                await registry.discover(conn, allowlist=self._tenant_allowlist)
            self._tenant_registry = registry
            self._definition_repository = DefinitionRepository(
                registry=registry,
                connection_factory=self.connection.definition_connection,
            )
            return registry

    async def qs_start(self, app: WebApp) -> None:
        # We are inside aiohttp's running loop here — capture it once so any
        # later sync caller of event_loop() gets the right one.
        self._loop = asyncio.get_running_loop()
        # Registry/repository must be ready before scheduler startup and
        # before the app accepts traffic: register()'s on_startup order
        # already places qs_start before the (conditional) QSScheduler
        # startup hook, and a failed discovery here propagates and fails
        # aiohttp startup (readiness), rather than serving with no registry.
        registry = await self.initialize_tenants()
        app["qs_tenant_registry"] = registry
        app["qs_definition_repository"] = self._definition_repository

    async def qs_stop(self, app: WebApp) -> None:
        pass
