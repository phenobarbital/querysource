from collections.abc import Iterable
from typing import Any, Optional

from aiohttp import web
from aiohttp.web_exceptions import HTTPException
from navconfig import DEBUG
from navconfig.logging import logging
from navigator.views import BaseHandler
from navigator_session import SessionData, get_session

from ..auth import ResourceType

# Config:
from ..auth.enforcement import build_eval_context, evaluate, resolve_evaluator
from ..auth.query_scope import QueryScope, request_definition, uses_query_scope
from ..auth.request_gate import enforce_request_pbac, get_request_session
from ..conf import QS_PBAC_ALLOW_SESSIONLESS_AUTHZ
from ..connections import QueryConnection
from ..exceptions import QueryException
from ..interfaces.connections import EXTERNAL_PROVIDERS

# Queries:
from ..queries.qs import QS

# Tenants:
from ..tenants import LoadedDefinition, QueryIdentity

# Output Formats:
from ..types import mime_formats, mime_types
from ..utils.errors import build_error_payload
from ..utils.events import enable_uvloop

enable_uvloop()

# Sentinel used to distinguish "not yet cached" from "cached as None".
_SENTINEL = object()


class AbstractHandler(BaseHandler):
    # Class-level default so error helpers (Error/critical/Except) can always
    # read ``self.debug`` even if ``post_init`` has not run (e.g. instances
    # built via ``__new__`` in tests). ``post_init`` overrides it per-instance.
    debug: bool = DEBUG

    def post_init(self, *args, **kwargs):
        self.logger = logging.getLogger('QS.Handler')
        if not self.logger.handlers:
            logger_handler = logging.StreamHandler()  # Handler for the logger
        else:
            logger_handler = self.logger.handlers[0]
        logger_handler.setFormatter(
            logging.Formatter(
                '[%(levelname)s] %(asctime)s [%(name)s|%(lineno)d] :: %(message)s'
            )
        )
        self.logger.addHandler(logger_handler)
        self._lasterr = None
        self.slug: str = None
        self._compression: str = None
        self._columns: list = []
        self.debug: bool = DEBUG

    def format(
        self,
        request: web.Request,
        args: dict,
        ctype: str = None
    ) -> str:
        """Extract Output format from Arguments.

        TODO: add @json declaration in QueryParams.
        """
        # determine using content negotiation
        f = None
        try:
            if accept := request.headers.get('Content-Type'):
                f = mime_types[accept]
            elif accept := request.headers.get('Accept'):
                f = mime_types[accept]
        except KeyError:
            pass
        if ctype is not None:  # Ctype passed by user:
            if ctype in mime_formats:
                return ctype
            else:
                f = 'json'
        try:
            f = args['queryformat']
            del args['queryformat']
        except (KeyError, ValueError, TypeError):
            pass
        return f

    def NoData(
        self,
        message: str = 'Data Not Found',
        headers: dict = None
    ) -> web.Response:
        if not headers:
            headers = {
                "x-message": message
            }
        else:
            headers['x-message'] = message
        # aiohttp's header serializer rejects non-str values (and reports the
        # error as "non-str key None"). Drop None entries and stringify the
        # rest so callers can pass raw values without manual sanitisation.
        clean_headers = {
            str(k): str(v) for k, v in headers.items() if v is not None
        }
        return web.Response(headers=clean_headers, status=204)

    def NotFound(self, message: str, exception: BaseException = None):
        """Raised when Data not Found.

        Routes through ``build_error_payload`` so that in production
        (``self.debug=False``) the response body never contains raw exception
        text or internal paths.
        """
        payload = build_error_payload(
            category="not_found",
            status=404,
            exception=exception,
            debug=self.debug,
            logger=self.logger,
            public_message=message if self.debug else None,
        )
        args = {
            "reason": payload["error"],
            "text": self._json.dumps(payload),
            "headers": {
                "X-MESSAGE": payload["error"],
                "X-STATUS": "404",
            },
            "content_type": "application/json",
        }
        raise web.HTTPNotFound(**args)

    def Error(
        self,
        reason: dict = None,
        message: str = None,
        exception: BaseException = None,
        stacktrace: str = None,
        code: int = 400,
        detail: dict | None = None,
    ) -> HTTPException:
        """Error.

        Useful Function to raise Errors.

        Builds a client-safe error payload via ``build_error_payload``.
        In production (``self.debug=False``) no traceback, raw DB text, or
        internal paths are exposed to the client; full detail is logged
        server-side tagged with ``error_id``.

        Args:
            reason (dict): Ignored — present for backwards-compatibility.
                The body is now always built by ``build_error_payload``.
            message (str): Exception message / short description.
            exception (BaseException, optional): Caught exception. Defaults to None.
            stacktrace (str, optional): Pre-captured traceback string.
                Forwarded to the server log only; never in the client body.
            code (int, optional): HTTP error code. Defaults to 400.
            detail (dict, optional): client-safe structured error; when given, ``message`` is
                public in every mode and ``detail`` is emitted as the payload's ``detail``.

        Warning:
            Passing ``detail`` disables production redaction of ``message``:
            both are sent to the client even when ``self.debug`` is False.
            Only pass ``detail`` when ``message`` and ``detail`` are built
            from client-safe, caller-authored text (e.g. validation errors
            about the request itself). Never pass ``detail`` with a message
            derived from ``str(exception)``, driver/DB errors, SQL text,
            file paths, credentials or tracebacks — use ``exception=`` for
            those so they are only logged server-side.
        """
        # Map HTTP status code to a formatter category
        if code == 404:
            category = "not_found"
        elif code in (400, 401, 402, 403, 406, 409, 412, 422, 428):
            category = "query_error"
        else:
            category = "server_error"

        payload = build_error_payload(
            category=category,
            status=code,
            exception=exception,
            debug=self.debug,
            logger=self.logger,
            # ``detail`` opts ``message`` into the public body in every mode;
            # callers must keep both client-safe (see the Warning above).
            public_message=message if (self.debug or detail is not None) else None,
            public_detail=detail,
        )
        args = {
            "reason": payload["error"],
            "text": self._json.dumps(payload),
            "headers": {
                "X-MESSAGE": payload["error"],
                "X-STATUS": str(code),
            },
            "content_type": "application/json",
        }
        if code == 400:
            obj = web.HTTPBadRequest(**args)
        elif code == 401:
            obj = web.HTTPUnauthorized(**args)
        elif code == 403:  # forbidden
            obj = web.HTTPForbidden(**args)
        elif code == 404:  # not found
            obj = web.HTTPNotFound(**args)
        elif code == 406:  # Not acceptable
            obj = web.HTTPNotAcceptable(**args)
        elif code == 409:  # conflict (e.g. delegated identity not linked)
            obj = web.HTTPConflict(**args)
        elif code == 412:
            obj = web.HTTPPreconditionFailed(**args)
        elif code == 428:
            obj = web.HTTPPreconditionRequired(**args)
        elif code == 422:  # Unprocessable Entity (e.g. data/validation errors)
            obj = web.HTTPUnprocessableEntity(**args)
        elif code == 502:  # the datasource answered with an error
            obj = web.HTTPBadGateway(**args)
        elif code == 503:  # the datasource is unreachable or out of connections
            obj = web.HTTPServiceUnavailable(**args)
        else:
            obj = web.HTTPBadRequest(**args)
        return obj

    def Except(
        self,
        reason: dict = None,
        message: str = None,
        exception: BaseException = None,
        stacktrace: str = None,
        headers: dict = None,
        code: int = 500
    ) -> HTTPException:
        """Except.

        Handles unexpected / server-side exceptions.

        Delegates to ``build_error_payload`` which logs the full traceback
        server-side tagged with ``error_id``.  In production (``self.debug=False``)
        the client body contains only ``error``, ``status``, and ``error_id`` —
        no traceback, no raw exception text, no ``X-ERROR`` header.

        Args:
            reason (dict): Ignored — present for backwards-compatibility.
            message (str): Short description of the failure context.
            exception (BaseException, optional): Caught exception.
            stacktrace (str, optional): Pre-captured traceback string (logged only).
            headers (dict, optional): Extra headers to add to the response.
            code (int, optional): HTTP status code. Defaults to 500.
        """
        if not headers:
            headers = {}

        payload = build_error_payload(
            category="server_error",
            status=code,
            exception=exception,
            debug=self.debug,
            logger=self.logger,
            public_message=message if self.debug else None,
        )
        response_headers: dict = {
            "X-MESSAGE": payload["error"],
            "X-STATUS": str(code),
            **headers,
        }
        # Only expose the raw exception string in the X-ERROR header when debug
        if self.debug and exception is not None:
            # HTTP header values may not contain embedded CR/LF (aiohttp
            # raises on write) — FEAT-146 routes multi-line OutputError text
            # through this path via Except(code=500), so collapse to a
            # single line here too (same treatment as payload["error"] in
            # build_error_payload and the X-Output-Errors header).
            response_headers["X-ERROR"] = " ".join(str(exception).splitlines())

        args = {
            "reason": payload["error"],
            "text": self._json.dumps(payload),
            "headers": response_headers,
            "content_type": "application/json",
        }
        if code == 500:
            obj = web.HTTPInternalServerError(**args)
        elif code == 501:
            obj = web.HTTPNotImplemented(**args)
        else:
            obj = web.HTTPServiceUnavailable(**args)
        return obj

    async def get_source(
        self,
        request,
        slug,
        conditions,
        **kwargs
    ) -> QS:
        try:
            query = QS(
                slug=slug,
                conditions=conditions,
                loop=self._loop,
                request=request,
                lazy=False,
                **kwargs
            )
            return query
        except Exception as err:
            self.logger.exception(err, stack_info=True)
            raise QueryException(
                f"Error getting QS provider for slug {slug}, error: {err}"
            ) from err

    # ── FEAT-091: PBAC helpers ────────────────────────────────────────────

    async def _get_user_session(
        self,
        request: web.Request,
    ) -> Optional[SessionData]:
        """Extract and memoize the user session from the current request.

        Delegates to :func:`querysource.auth.request_gate.get_request_session`
        (FEAT-160), passing this module's ``get_session`` so patches of
        ``querysource.handlers.abstract.get_session`` keep applying.
        Memoizes the result on ``request['user_session']``. Returns ``None``
        when navigator_session is unavailable or no session exists.

        Args:
            request: The current aiohttp web request.

        Returns:
            SessionData or None.
        """
        return await get_request_session(
            request, logger=self.logger, session_getter=get_session,
        )

    async def _enforce_pbac(
        self,
        request: web.Request,
        resource_type,
        resource_name: str,
        action: str,
    ) -> None:
        """Evaluate a single PBAC decision; raise web.HTTPNotFound on deny.

        Delegates to :func:`querysource.auth.request_gate.enforce_request_pbac`
        (FEAT-160). The session comes from ``self._get_user_session`` and the
        sessionless-authz flag from this module's
        ``QS_PBAC_ALLOW_SESSIONLESS_AUTHZ``, both looked up at call time, so
        instance mocks and module patches behave exactly as before.

        Args:
            request: The current aiohttp web request.
            resource_type: navigator_auth ResourceType (or string shim value).
            resource_name: The resource identifier string.
            action: The action string, e.g. ``"slug:execute"``.

        Raises:
            web.HTTPNotFound: When the evaluator denies access, or when
                PBAC is enabled but the request has no user session.
        """
        await enforce_request_pbac(
            request,
            resource_type,
            resource_name,
            action,
            logger=self.logger,
            session_resolver=self._get_user_session,
            allow_sessionless=QS_PBAC_ALLOW_SESSIONLESS_AUTHZ,
        )

    async def _source_driver(self, datasource: str) -> str:
        """Return the driver name used for ``driver:use`` on a source.

        The built-in, semantic, and external providers are not datasource
        registry entries. Registered datasource names resolve to their driver;
        an unregistered provider keeps its own name, matching connection
        provider resolution.
        """
        if datasource in ('db', 'semantic', *EXTERNAL_PROVIDERS):
            return datasource
        source = await QueryConnection().get_datasource(datasource)
        if source:
            return source.driver
        return datasource

    async def _enforce_named_datasource(self, request: web.Request, name: str) -> None:
        """Require the source grants when ``name`` is a registered datasource.

        A plain driver name is left alone: it needs no ``datasource:use``.

        Raises:
            web.HTTPNotFound: When a check is denied or the lookup fails.
        """
        if request.app.get("security") is None or name in ('db', 'semantic', 'pg_admin', *EXTERNAL_PROVIDERS):
            return
        try:
            source = await QueryConnection().get_datasource(name)
        except Exception as err:  # pylint: disable=W0703
            self.logger.warning("Unable to look up a datasource; error_type=%s", type(err).__name__)
            raise web.HTTPNotFound() from err
        if source:
            await self._enforce_sources(request, (name,))

    async def _enforce_sources(
        self,
        request: web.Request,
        datasources: Iterable[str],
        drivers: Iterable[str] = (),
        unresolved: Iterable[str] = (),
    ) -> None:
        """Check datasource and driver use for a collection of sources.

        Args:
            request: The current aiohttp web request.
            datasources: Datasource or provider names to check.
            drivers: Extra driver names to check, in addition to the driver
                of every name in ``datasources``.
            unresolved: Datasource names checked without looking up a driver,
                for callers that already pass the driver in ``drivers``.

        Raises:
            web.HTTPNotFound: When a check is denied or source resolution
                fails.
        """
        if request.app.get("security") is None:
            return

        names = sorted({str(name) for name in datasources if name})
        resolved_drivers = {str(driver) for driver in drivers if driver}
        for name in names:
            try:
                resolved_drivers.add(await self._source_driver(name))
            except Exception as err:  # pylint: disable=W0703
                self.logger.warning(
                    "Unable to resolve source driver; error_type=%s",
                    type(err).__name__,
                )
                raise web.HTTPNotFound() from err

        await self._check_sources(request, sorted({*names, *unresolved}), resolved_drivers)

    async def _check_sources(
        self,
        request: web.Request,
        datasources: Iterable[str],
        drivers: Iterable[str],
    ) -> None:
        """Require ``datasource:use`` and ``driver:use`` for already resolved names."""
        for name in datasources:
            await self._enforce_pbac(
                request,
                resource_type=ResourceType.DATASOURCE,
                resource_name=name,
                action="datasource:use",
            )
        for driver in sorted(drivers):
            await self._enforce_pbac(
                request,
                resource_type=ResourceType.DRIVER,
                resource_name=driver,
                action="driver:use",
            )

    async def _enforce_source_use(
        self,
        request: web.Request,
        query: Any,
    ) -> tuple[str | None, str | None]:
        """Check the datasource and driver resolved for a built query.

        The semantic provider instance (``query._qs``) exposes the datasource
        and driver it resolved internally. Other providers use the query definition's provider name;
        a missing provider is checked as ``db``.
        """
        definition = getattr(getattr(query, '_qs', None), '_definition', None)
        provider_name = getattr(definition, 'provider', None)
        name = provider_name
        driver = None
        if provider_name == 'semantic':
            provider = getattr(query, '_qs', None)
            name = getattr(provider, '_datasource_name', None)
            driver = getattr(provider, '_driver', None)
            if request.app.get("security") is not None:
                await self._check_sources(request, (name or 'db',), (driver or 'db',))
        else:
            await self._enforce_sources(request, (name or 'db',))
        return name, driver

    async def _enforce_owned_slug(
        self,
        request: web.Request,
        identity: QueryIdentity,
        action: str,
        *,
        definition: LoadedDefinition | None = None,
        alias: str | None = None,
    ) -> None:
        """Evaluate existing slug rules with a detached, initially empty decision cache.

        Uses a shallow copy of the evaluator with cleared cache to ensure
        per-tenant isolation while preserving the policy index and app-level
        cache/TTL. Supports sessionless authorization when enabled.

        Args:
            request: The current aiohttp web request.
            identity: The QueryIdentity to enforce ownership for.
            definition: Resolved child snapshot when checking a MultiQuery.
            alias: Additional output name checked for inline pipelines.
            action: The action string, e.g. ``"slug:execute"``.

        Raises:
            web.HTTPNotFound: When the evaluator denies access, or when
                PBAC is enabled but the request has no user session.
        """
        pbac_enabled, detached = resolve_evaluator(request, detached=True)
        if not pbac_enabled:
            return  # PBAC disabled — fast-path no-op
        if detached is None:
            raise web.HTTPNotFound()

        # Extract session or use sessionless authz
        session = await self._get_user_session(request)
        authz_userinfo = None
        if session is None:
            if QS_PBAC_ALLOW_SESSIONLESS_AUTHZ:
                try:
                    from navigator_auth.conf import AUTHZ_BACKEND_KEY
                except ImportError:
                    AUTHZ_BACKEND_KEY = 'authz_backend'
                authz_backend = request.get(AUTHZ_BACKEND_KEY)
                if authz_backend:
                    backend = str(authz_backend)
                    authz_userinfo = {
                        'username': f'authz:{backend}',
                        'groups': ['authorized', backend],
                        'roles': [],
                    }
                    self.logger.info(
                        "PBAC sessionless authz (backend=%s): evaluating "
                        "slug ownership for %s as group 'authorized'",
                        backend,
                        identity.slug,
                    )
            if authz_userinfo is None:
                self.logger.info(
                    "PBAC denied (no session): slug=%s action=%s",
                    identity.slug,
                    action,
                )
                raise web.HTTPNotFound()

        # Build the evaluation context
        from navigator_auth.conf import AUTH_SESSION_OBJECT

        if authz_userinfo is not None:
            userinfo = authz_userinfo
            user = None
        else:
            userinfo = (
                session.get(AUTH_SESSION_OBJECT, {})
                if hasattr(session, 'get') else {}
            )
            if not isinstance(userinfo, dict):
                userinfo = {}
            user = userinfo if userinfo else None

        ctx = build_eval_context(
            userinfo=userinfo, user=user, session=session, request=request,
        )

        if uses_query_scope(detached):
            if definition is None:
                definition = await request_definition(request, identity)
            if definition.identity != identity:
                raise web.HTTPNotFound()
            QueryScope.from_definition(definition).bind(ctx)

        # Evaluate using the detached evaluator with the identity's slug
        decision = await evaluate(detached, ctx, "slug", identity.slug, action)
        if decision.allowed and alias is not None and alias != identity.slug:
            decision = await evaluate(detached, ctx, "slug", alias, action)
        if not decision.allowed:
            self.logger.info(
                "PBAC denied: slug=%s action=%s policy=%s reason=%s",
                identity.slug,
                action,
                decision.matched_policy,
                decision.reason,
            )
            raise web.HTTPNotFound()
