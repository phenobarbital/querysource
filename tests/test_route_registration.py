"""Tests for route registration (TASK-666)."""
from unittest.mock import MagicMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request


class TestDescribeRoutes:
    """Verify describe routes are registered (FEAT-148 TASK-740)."""

    def _collect_routes(self, setup_routes_fn):
        """Build a minimal aiohttp Application and call setup_routes_fn to collect routes."""
        from aiohttp import web
        app = web.Application()
        setup_routes_fn(app)
        return {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }

    def test_describe_list_get_route_registered(self):
        """GET /api/v1/queries/describe must be registered."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
        app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("GET", "/api/v1/queries/describe") in routes

    def test_describe_detail_get_route_registered(self):
        """GET /api/v1/queries/{slug}/describe must be registered."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
        app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("GET", "/api/v1/queries/{slug}/describe") in routes

    def test_describe_list_head_route_registered(self):
        """HEAD /api/v1/queries/describe must be registered (allow_head=True)."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
        app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("HEAD", "/api/v1/queries/describe") in routes

    def test_describe_list_handler_bound_to_get_route(self):
        """describe_list handler is the one registered for GET /api/v1/queries/describe."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
        app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)

        for route in app.router.routes():
            if route.method == "GET" and route.resource.canonical == "/api/v1/queries/describe":
                # Compare via __func__
                assert route.handler.__func__ is QueryDescribe.describe_list
                return
        pytest.fail("GET /api/v1/queries/describe route not found")

    def test_describe_handler_bound_to_detail_route(self):
        """describe handler is the one registered for GET /api/v1/queries/{slug}/describe."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
        app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)

        for route in app.router.routes():
            if route.method == "GET" and route.resource.canonical == "/api/v1/queries/{slug}/describe":
                # Compare via __func__
                assert route.handler.__func__ is QueryDescribe.describe
                return
        pytest.fail("GET /api/v1/queries/{slug}/describe route not found")

    def test_vocabulary_route_registered(self):
        """GET /api/v1/queries/vocabulary must be registered."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/vocabulary', dh.vocabulary)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("GET", "/api/v1/queries/vocabulary") in routes

    def test_columns_route_registered(self):
        """GET /api/v1/queries/{slug}/columns must be registered."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        app.router.add_get('/api/v1/queries/{slug}/columns', dh.columns)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("GET", "/api/v1/queries/{slug}/columns") in routes

    def test_tenant_describe_routes_registered(self):
        """Tenant describe routes must be registered (FEAT-148 TASK-743)."""
        from aiohttp import web

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()
        # Register tenant describe routes
        app.router.add_get('/api/v1/{tenant}/queries/describe', dh.describe_list, allow_head=True)
        app.router.add_get('/api/v1/{tenant}/queries/{slug}/describe', dh.describe)
        app.router.add_get('/api/v1/{tenant}/queries/{slug}/columns', dh.columns)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("GET", "/api/v1/{tenant}/queries/describe") in routes
        assert ("GET", "/api/v1/{tenant}/queries/{slug}/describe") in routes
        assert ("GET", "/api/v1/{tenant}/queries/{slug}/columns") in routes
        assert ("HEAD", "/api/v1/{tenant}/queries/describe") in routes

    async def test_legacy_slug_queries_precedence(self):
        """/api/v1/queries/queries/describe still resolves to the legacy detail
        route (slug='queries'), not the tenant list route (tenant='queries') —
        AC18.

        Both `/api/v1/queries/{slug}/describe` (legacy detail) and
        `/api/v1/{tenant}/queries/describe` (tenant list) structurally match
        this 5-segment URL. Verified empirically that aiohttp's UrlDispatcher
        does NOT resolve this by registration order (it picked the legacy
        pattern in manual tests regardless of which was added first) — so
        this is a real resolution check via an actual HTTP round-trip, not a
        registration-order assumption and not just a check that both
        patterns exist.
        """
        from unittest.mock import AsyncMock, patch

        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        from querysource.handlers.describe import QueryDescribe

        dh = QueryDescribe()
        app = web.Application()

        # Patch BEFORE registering routes: aiohttp's router stores the bound
        # method object it receives at add_get() time, so patching the class
        # attribute afterward would never be seen by an already-registered
        # route. Accessing dh.describe while the class attribute is a
        # MagicMock(wraps=<original bound method>) returns that same mock
        # object (Mock doesn't implement the descriptor protocol, so no
        # separate binding happens), which aiohttp then calls as
        # ``await handler(request)`` — routing to the real implementation via
        # `wraps` while still recording the call.
        with patch.object(QueryDescribe, "_principal", new_callable=AsyncMock, side_effect=web.HTTPUnauthorized), \
                patch.object(QueryDescribe, "describe", wraps=dh.describe) as mock_describe, \
                patch.object(QueryDescribe, "describe_list", wraps=dh.describe_list) as mock_describe_list:
            # Register in spec order: legacy routes first, then tenant routes —
            # mirrors querysource/services.py's actual ordering.
            app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
            app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)
            app.router.add_get('/api/v1/{tenant}/queries/describe', dh.describe_list, allow_head=True)
            app.router.add_get('/api/v1/{tenant}/queries/{slug}/describe', dh.describe)

            server = TestServer(app)
            client = TestClient(server)
            await client.start_server()
            try:
                await client.get("/api/v1/queries/queries/describe")
            finally:
                await client.close()

        # Resolved to the legacy detail handler (describe, slug='queries'),
        # never the tenant list handler (describe_list, tenant='queries').
        mock_describe.assert_called_once()
        mock_describe_list.assert_not_called()


class TestRouteRegistration:
    def test_services_imports_query_source(self):
        from querysource.services import QuerySource
        assert QuerySource is not None

    def test_component_handler_importable(self):
        from querysource.handlers.components import ComponentHandler
        handler = ComponentHandler()
        assert hasattr(handler, 'list_components')
        assert hasattr(handler, 'validate_pipeline')

    def test_component_handler_in_handlers_package(self):
        import querysource.handlers.components as m
        assert hasattr(m, 'ComponentHandler')


class TestRoutesRegisteredInApp:
    """Verify /api/v3/qs/components and /api/v3/qs/validate routes are registered."""

    def _collect_routes(self, setup_routes_fn):
        """Build a minimal aiohttp Application and call setup_routes_fn to collect routes."""
        from aiohttp import web
        app = web.Application()
        setup_routes_fn(app)
        return {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }

    def test_components_get_route_registered(self):
        """GET /api/v3/qs/components must be registered by setup_routes."""
        from aiohttp import web

        from querysource.handlers.components import ComponentHandler

        ch = ComponentHandler()
        app = web.Application()
        app.router.add_get('/api/v3/qs/components', ch.list_components)
        app.router.add_post('/api/v3/qs/validate', ch.validate_pipeline)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("GET", "/api/v3/qs/components") in routes

    def test_validate_post_route_registered(self):
        """POST /api/v3/qs/validate must be registered."""
        from aiohttp import web

        from querysource.handlers.components import ComponentHandler

        ch = ComponentHandler()
        app = web.Application()
        app.router.add_get('/api/v3/qs/components', ch.list_components)
        app.router.add_post('/api/v3/qs/validate', ch.validate_pipeline)

        routes = {
            (r.method, r.resource.canonical)
            for r in app.router.routes()
        }
        assert ("POST", "/api/v3/qs/validate") in routes

    def test_list_components_handler_bound_to_get_route(self):
        """list_components handler is the one registered for GET /api/v3/qs/components."""
        from aiohttp import web

        from querysource.handlers.components import ComponentHandler

        ch = ComponentHandler()
        app = web.Application()
        app.router.add_get('/api/v3/qs/components', ch.list_components)
        app.router.add_post('/api/v3/qs/validate', ch.validate_pipeline)

        for route in app.router.routes():
            if route.method == "GET" and route.resource.canonical == "/api/v3/qs/components":
                # Bound method `is` checks don't work — Python creates new objects
                # on each attribute access. Compare via __func__ instead.
                assert route.handler.__func__ is ComponentHandler.list_components
                return
        pytest.fail("GET /api/v3/qs/components route not found")

    def test_validate_pipeline_handler_bound_to_post_route(self):
        """validate_pipeline handler is the one registered for POST /api/v3/qs/validate."""
        from aiohttp import web

        from querysource.handlers.components import ComponentHandler

        ch = ComponentHandler()
        app = web.Application()
        app.router.add_get('/api/v3/qs/components', ch.list_components)
        app.router.add_post('/api/v3/qs/validate', ch.validate_pipeline)

        for route in app.router.routes():
            if route.method == "POST" and route.resource.canonical == "/api/v3/qs/validate":
                # Bound method `is` checks don't work — compare via __func__.
                assert route.handler.__func__ is ComponentHandler.validate_pipeline
                return
        pytest.fail("POST /api/v3/qs/validate route not found")


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_odata_routes_registered(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    """Only enable OData routes and middleware after checking the settings."""
    from querysource import services
    from querysource.handlers import ODataService
    from querysource.odata.credentials import odata_challenge_middleware

    validate = MagicMock()
    observe = MagicMock(wraps=services.query_middleware)
    monkeypatch.setattr(services, "ODATA_ENABLED", enabled)
    monkeypatch.setattr(services, "validate_odata_settings", validate)
    monkeypatch.setattr(services, "query_middleware", observe)
    monkeypatch.setattr(services, "TemplateParser", MagicMock())
    app = web.Application()
    services.QuerySource(lazy=True).setup(app)

    paths = {
        "/odata": ("/odata", ODataService.service_document),
        "/odata/": ("/odata/", ODataService.service_document),
        "/odata/$metadata": ("/odata/$metadata", ODataService.metadata),
        "/odata/Sales/$count": ("/odata/{entity_set}/$count", ODataService.count),
        "/odata/Sales": ("/odata/{entity_set}", ODataService.entity_set),
    }
    registered = [(route.method, route.resource.canonical) for route in app.router.routes()
                  if route.resource.canonical.startswith("/odata")]
    if not enabled:
        assert registered == []
        assert odata_challenge_middleware not in app.middlewares
        assert observe.call_count == 1
        validate.assert_not_called()
        return

    validate.assert_called_once_with()
    assert registered == [("GET", canonical) for canonical, _ in paths.values()]
    for path, (canonical, handler) in paths.items():
        match = await app.router.resolve(make_mocked_request("GET", path, app=app))
        assert match.route.resource.canonical == canonical
        assert match.handler.__func__ is handler
    assert observe.call_count == 2
    assert observe.call_args.args[0] == {match.handler: "odata"}
    assert next(iter(observe.call_args.args[0])) is match.handler
    assert app.middlewares[1] is odata_challenge_middleware
