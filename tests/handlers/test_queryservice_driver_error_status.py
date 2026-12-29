"""A datasource failure must not answer 400: the request itself was valid.

A 400 tells the client its request is wrong and must not be repeated, so
Power BI aborts a whole refresh on it. A connection/driver failure is a
backend condition and answers 503, which clients treat as transient.
"""
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from asyncdb.exceptions import ProviderError

from querysource.exceptions import DriverError, ParserError
from querysource.handlers.service import QueryService


def _make_handler() -> QueryService:
    """Construct a QueryService instance without invoking __init__."""
    h = QueryService.__new__(QueryService)
    h.logger = MagicMock()
    h._loop = None
    h._json = MagicMock()
    h._json.dumps = MagicMock(return_value="{}")
    h.query_parameters = MagicMock(return_value={})
    h.match_parameters = MagicMock(return_value={'slug': 'test_slug'})
    h.json_data = AsyncMock(side_effect=TypeError)
    h.format = MagicMock(return_value='json')
    return h


def _make_request() -> MagicMock:
    """Build a minimal mock request."""
    req = MagicMock(spec=web.Request)
    req.app = {}
    req.headers = {}
    req.get = MagicMock(side_effect=lambda key, default=None: default)
    return req


def _failing_source(error: BaseException) -> MagicMock:
    """Return a query object whose build_provider raises ``error``."""
    query = MagicMock()
    query.build_provider = AsyncMock(side_effect=error)
    return query


@pytest.mark.parametrize("code", [502, 503])
def test_error_maps_backend_codes(code: int):
    exc = _make_handler().Error(message="backend", code=code)
    assert exc.status == code


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [DriverError("pool exhausted"), ProviderError("connection refused")]
)
async def test_query_driver_error_answers_503(error: BaseException):
    h = _make_handler()
    h.get_source = AsyncMock(return_value=_failing_source(error))
    with pytest.raises(web.HTTPServiceUnavailable):
        await h.query(_make_request())


@pytest.mark.asyncio
async def test_query_driver_error_from_get_source_answers_503():
    h = _make_handler()
    h.get_source = AsyncMock(side_effect=DriverError("connection lost"))
    with pytest.raises(web.HTTPServiceUnavailable):
        await h.query(_make_request())


@pytest.mark.asyncio
async def test_query_parser_error_still_answers_400():
    h = _make_handler()
    h.get_source = AsyncMock(return_value=_failing_source(ParserError("bad slug")))
    with pytest.raises(web.HTTPBadRequest):
        await h.query(_make_request())


@pytest.mark.asyncio
async def test_get_columns_driver_error_answers_503():
    h = _make_handler()
    h.get_source = AsyncMock(return_value=_failing_source(DriverError("pool exhausted")))
    response = await h.get_columns(_make_request())
    assert response.status == 503
