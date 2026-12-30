"""QSUrlService: 400 detail, PBAC ordering, ?q= form, decode-once (spec AC5-AC8).

Every test patches ``querysource.handlers.qsurl.parse`` on purpose: the qsurl
grammar has its own tests, so these isolate the handler's own logic (source
assembly, PBAC ordering, capability probe wiring, translate.split integration,
error envelope). ``translate.split`` itself (TASK-771) is real and unmocked
wherever a full IR is supplied.
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from querysource.handlers.qsurl import QSUrlService
from querysource.qsurl import QSUrlError


def _handler() -> QSUrlService:
    h = QSUrlService.__new__(QSUrlService)
    h.logger = MagicMock()
    h._loop = None
    h.debug = False
    h._json = MagicMock()
    h._json.dumps = json.dumps
    return h


def _request(app_dict=None) -> web.Request:
    req = MagicMock(spec=web.Request)
    req.app = app_dict or {}
    req.headers = {}
    req.get = (app_dict or {}).get
    return req


def _ir(**over) -> dict:
    ir = {
        "slug": "s",
        "fields": [],
        "filter": None,
        "sort": [],
        "limit": None,
        "offset": None,
        "distinct": False,
        "requires": [],
    }
    ir.update(over)
    return ir


BASE_CAPS = frozenset({"select", "filter", "in_list", "null_check"})


async def test_parse_error_is_400_with_detail():
    h = _handler()
    h.query_parameters = MagicMock(return_value={})
    h.match_parameters = MagicMock(return_value={"path": "stores:order(x)"})
    h.json_data = AsyncMock(side_effect=TypeError)
    err = QSUrlError(
        "parse",
        "unknown pipeline operator `:order`; expected one of: :sort, :top, :limit, :skip, :offset, :distinct",
        offset=18,
        pointer="stores:order(x)\n                  ^",
    )
    with patch("querysource.handlers.qsurl.parse", side_effect=err):
        with pytest.raises(web.HTTPBadRequest) as exc_info:
            await h.query(_request())
    body = json.loads(exc_info.value.text)
    assert exc_info.value.status == 400
    assert body["detail"]["kind"] == "parse"
    assert body["detail"]["pointer"]


async def test_pbac_deny_before_capability_probe():
    h = _handler()
    h.query_parameters = MagicMock(return_value={})
    h.match_parameters = MagicMock(return_value={"path": "stores"})
    h.json_data = AsyncMock(side_effect=TypeError)
    h._enforce_slug_execute = AsyncMock(side_effect=web.HTTPNotFound())
    h.resolve_capabilities = AsyncMock()
    h.get_source = AsyncMock()
    with patch("querysource.handlers.qsurl.parse", return_value=_ir(slug="stores")):
        with pytest.raises(web.HTTPNotFound):
            await h.query(_request())
    h.resolve_capabilities.assert_not_awaited()
    h.get_source.assert_not_awaited()


async def test_q_form_joins_slug_and_rest():
    h = _handler()
    h.query_parameters = MagicMock(return_value={"q": "{a}?b=1"})
    h.match_parameters = MagicMock(return_value={"path": "stores"})
    h.json_data = AsyncMock(side_effect=TypeError)
    captured = {}

    def _fake_parse(source):
        captured["source"] = source
        raise QSUrlError("parse", "boom")

    with patch("querysource.handlers.qsurl.parse", side_effect=_fake_parse):
        with pytest.raises(web.HTTPBadRequest):
            await h.query(_request())
    assert captured["source"] == "stores{a}?b=1"


async def test_q_with_nonbare_path_is_400():
    h = _handler()
    h.query_parameters = MagicMock(return_value={"q": "?b=1"})
    h.match_parameters = MagicMock(return_value={"path": "stores{a}"})
    h.json_data = AsyncMock(side_effect=TypeError)
    with pytest.raises(web.HTTPBadRequest) as exc_info:
        await h.query(_request())
    body = json.loads(exc_info.value.text)
    assert body["detail"]["kind"] == "parse"


async def test_q_not_in_conditions():
    h = _handler()
    h.query_parameters = MagicMock(return_value={"q": "?x=1"})
    h.match_parameters = MagicMock(return_value={"path": "stores"})
    h.json_data = AsyncMock(side_effect=TypeError)
    h._enforce_slug_execute = AsyncMock()
    h.resolve_capabilities = AsyncMock(return_value=(BASE_CAPS, True))
    captured = {}

    async def _fake_get_source(_request, _slug, conditions, **_kwargs):
        captured["conditions"] = conditions
        return None  # short-circuits to "Unable to get Provider" Error

    h.get_source = _fake_get_source
    with patch("querysource.handlers.qsurl.parse", return_value=_ir(slug="stores")):
        with pytest.raises(web.HTTPBadRequest):
            await h.query(_request())
    assert "q" not in captured["conditions"]


@pytest.mark.parametrize(("provider", "driver"), [("pg", "pg"), ("warehouse", "bigquery")])
async def test_denied_driver_is_404(provider, driver):
    """A denial on the real driver of the slug stops the query before any output."""
    h = _handler()
    h.query_parameters = MagicMock(return_value={})
    h.match_parameters = MagicMock(return_value={"path": "stores"})
    h.json_data = AsyncMock(side_effect=TypeError)
    h._enforce_slug_execute = AsyncMock()
    h.resolve_capabilities = AsyncMock(return_value=(BASE_CAPS, True))
    h._source_driver = AsyncMock(return_value=driver)

    async def _enforce_pbac(_request, *, resource_type, resource_name, action):
        if (action, resource_name) == ("driver:use", driver):
            raise web.HTTPNotFound()

    h._enforce_pbac = _enforce_pbac
    query = MagicMock()
    query._qs._definition.provider = provider
    query.build_provider = AsyncMock()
    query.close = AsyncMock()
    h.get_source = AsyncMock(return_value=query)
    with patch("querysource.handlers.qsurl.parse", return_value=_ir(slug="stores")):
        with patch("querysource.handlers.qsurl.DataOutput") as output:
            with pytest.raises(web.HTTPNotFound):
                await h.query(_request({"security": object()}))
    h._source_driver.assert_awaited_once_with(provider)
    output.assert_not_called()


async def test_unsupported_capability_is_400():
    h = _handler()
    h.query_parameters = MagicMock(return_value={})
    h.match_parameters = MagicMock(return_value={"path": "s"})
    h.json_data = AsyncMock(side_effect=TypeError)
    h._enforce_slug_execute = AsyncMock()
    h.resolve_capabilities = AsyncMock(return_value=(BASE_CAPS, True))
    ir = _ir(
        filter={"and": [{"column": {"fn": "lower", "args": ["a"]}, "expression": "==", "value": "1"}]},
        requires=["select", "filter", "functions"],
    )
    with patch("querysource.handlers.qsurl.parse", return_value=ir):
        with pytest.raises(web.HTTPBadRequest) as exc_info:
            await h.query(_request())
    body = json.loads(exc_info.value.text)
    assert body["detail"]["kind"] == "unsupported"
    assert "functions" in body["detail"]["message"]


async def test_decodes_once_via_real_router(monkeypatch):
    """GET /api/v1/services/qsurl/s%3Fa%3D'x%2527' -> source == "s?a='x%27'" (decode-once)."""
    app = web.Application()
    handler = QSUrlService()
    app.router.add_get("/api/v1/services/qsurl/{path:.*}", handler.query)
    captured = {}

    def _fake_parse(source):
        captured["source"] = source
        raise QSUrlError("parse", "boom")

    monkeypatch.setattr("querysource.handlers.qsurl.parse", _fake_parse)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        resp = await client.get("/api/v1/services/qsurl/s%3Fa%3D'x%2527'")
        assert resp.status == 400
    finally:
        await client.close()
    assert captured["source"] == "s?a='x%27'"
