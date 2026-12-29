"""Query usage telemetry at the HTTP and provider boundaries."""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from navigator_auth.abac.audit import AuditLog
from navigator_auth.abac.otel import _OtelAuditSink

from querysource.queries import query_log
from querysource.queries.qs import QS


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 204, 403, 500])
async def test_usage_once(status: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """One safe OTLP event, primary write and metric pair, including exceptions."""
    async def execute(request: web.Request) -> web.Response:
        """Simulate both responses and exceptions."""
        request["qs_cache_status"] = "hit"
        if status == 403:
            raise web.HTTPForbidden()
        if status == 500:
            raise RuntimeError("internal detail")
        return web.Response(status=status)

    calls, duration = MagicMock(), MagicMock()
    monkeypatch.setattr(query_log, "_calls", calls)
    monkeypatch.setattr(query_log, "_duration", duration)
    audit = AuditLog()
    sink = MagicMock()
    monkeypatch.setattr(audit, "_otel", sink)
    monkeypatch.setattr(audit, "_family", "log")
    monkeypatch.setattr(audit, "_log_primary", AsyncMock())
    app = web.Application(middlewares=[query_log.query_middleware({execute: "query"})])
    app["abac"] = SimpleNamespace(_auditlog=audit)
    app.router.add_post("/queries/{slug}", execute)
    with caplog.at_level(logging.INFO, logger=query_log.__name__):
        async with TestClient(TestServer(app)) as client:
            response = await client.post("/queries/report?name=private", json={"query": "SELECT 42"})
            assert response.status == status
    logs = [r.getMessage() for r in caplog.records if r.name == query_log.__name__]
    assert len(logs) == 1 and "QS invocation" in logs[0]
    sink.offer.assert_called_once()
    assert _OtelAuditSink._valid_event(*sink.offer.call_args.args)
    fields = sink.offer.call_args.args[2]
    assert fields["event.name"] == "querysource.query.usage"
    assert fields["http.response.status_code"] == status
    assert fields["querysource.slug"] == "report"
    assert fields["querysource.cache"] == "hit"
    assert fields["querysource.outcome"] == ("success" if status < 400 else "error")
    audit._log_primary.assert_awaited_once()
    calls.add.assert_called_once()
    duration.record.assert_called_once()
    assert duration.record.call_args.args[0] >= 0
    assert calls.add.call_args.args[1] == duration.record.call_args.args[1]
    assert "report" not in str(calls.add.call_args)
    for private in ("SELECT 42", "private", "internal detail"):
        assert private not in str((logs, fields, audit._log_primary.await_args))


@pytest.mark.asyncio
async def test_broken_audit_preserves_result() -> None:
    """A failed shared audit writer cannot turn a query response into an HTTP error."""
    async def execute(request: web.Request) -> web.Response:
        """Return a known response."""
        return web.Response(status=201)

    audit = SimpleNamespace(log=AsyncMock(side_effect=RuntimeError()))
    app = web.Application(middlewares=[query_log.query_middleware({execute: "query"})])
    app["auth"] = SimpleNamespace(_auditlog=audit)
    app.router.add_get("/queries", execute)
    async with TestClient(TestServer(app)) as client:
        assert (await client.get("/queries")).status == 201
    audit.log.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("resolved", "safe_slug"),
    [(None, "-"), ("monthly-sales", "monthly-sales"), ("private filter", "-")],
)
async def test_odata_usage_observes_late_slug(
    monkeypatch: pytest.MonkeyPatch,
    resolved: str | None,
    safe_slug: str,
) -> None:
    """Leave key handling to the inner middleware and sanitize the late audit value."""

    async def entity_set(request: web.Request) -> web.Response:
        """Simulate a slug populated by the handler after authorization."""
        if resolved is not None:
            request["qs_odata_slug"] = resolved
        return web.Response()

    write = AsyncMock()
    monkeypatch.setattr(query_log, "_write_usage", write)
    observe = query_log.query_middleware({entity_set: "odata"})
    app = web.Application(middlewares=[observe])
    app.router.add_get("/odata/{entity_set}", entity_set)
    app.freeze()
    request = make_mocked_request("GET", "/odata/Sales?apikey=private", headers={"X-API-KEY": "private"}, app=app)
    assert (await app._handle(request)).status == 200

    write.assert_awaited_once()
    _, fields, message = write.await_args.args
    assert fields["querysource.operation"] == "odata"
    assert fields["querysource.slug"] == safe_slug
    assert "private" not in message and "Sales" not in message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "refresh", "payload", "expected"),
    [
        (True, False, b'[{"a":1}]', "hit"),
        (True, False, b"broken", "miss"),
        (True, False, None, "miss"),
        (True, True, b'[{"a":1}]', "refresh"),
        (False, False, None, "disabled"),
    ],
)
async def test_cache_status(enabled: bool, refresh: bool, payload: bytes | None, expected: str) -> None:
    """Only successfully deserialized cached results count as hits."""
    request = make_mocked_request("GET", "/queries/report")
    query = QS(slug="report", request=request)
    query.is_cached = enabled
    query._qs = MagicMock()
    query._qs.refresh.return_value = refresh
    query._qs.accepts.return_value = None
    query._qs.query = AsyncMock(side_effect=asyncio.CancelledError)
    query._conn = None
    query._output_format = AsyncMock()
    query.result_cache_key = MagicMock(return_value="key")
    query.connection = SimpleNamespace(
        in_cache=AsyncMock(return_value=bool(payload)), from_cache=AsyncMock(return_value=payload), dispose=AsyncMock(),
    )
    if expected == "hit":
        await query.query()
        query._qs.query.assert_not_awaited()
    else:
        with pytest.raises(asyncio.CancelledError):
            await query.query()
        query._qs.query.assert_awaited_once()
    assert request["qs_cache_status"] == expected


@pytest.mark.asyncio
@pytest.mark.integration
async def test_shared_otlp_export_and_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real OTLP exporter drains the borrowed queue on app cleanup."""
    from navigator_auth.abac import audit
    from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest

    from querysource.auth import setup_pbac

    received: list[bytes] = []

    async def collect(request: web.Request) -> web.Response:
        """Capture a binary OTLP request on loopback."""
        received.append(await request.read())
        return web.Response(content_type="application/x-protobuf")

    async def execute(request: web.Request) -> web.Response:
        """Represent a driver that reported an error inside a successful HTTP response."""
        request["qs_execution_error"] = True
        return web.Response()

    collector = web.Application()
    collector.router.add_post("/v1/logs", collect)
    async with TestServer(collector) as server:
        monkeypatch.setattr(audit, "ENABLE_AUDIT_LOG", True)
        monkeypatch.setattr(audit, "AUDIT_BACKEND", "otel")
        monkeypatch.setattr("navigator_auth.conf.AUDIT_OTEL_TARGET", "otlp")
        monkeypatch.setenv("NAVAUTH_OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", str(server.make_url("/v1/logs")))
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        monkeypatch.delenv("NAVAUTH_OTEL_EXPORTER_OTLP_LOGS_HEADERS", raising=False)
        monkeypatch.delenv("NAVAUTH_OTEL_EXPORTER_OTLP_HEADERS", raising=False)
        app = web.Application(middlewares=[query_log.query_middleware({execute: "executor"})])
        app.router.add_get("/queries", execute)
        pdp, _, _ = setup_pbac(app)
        assert pdp is not None
        async with TestClient(TestServer(app)) as client:
            assert (await client.get("/queries")).status == 200
        assert pdp._auditlog._otel.stats()["enqueued"] == 1
    assert len(received) == 1
    batch = ExportLogsServiceRequest.FromString(received[0])
    records = batch.resource_logs[0].scope_logs[0].log_records
    assert len(records) == 1
    attributes = {a.key: a.value.string_value for a in records[0].attributes}
    assert attributes["event.name"] == "querysource.query.usage"
    assert attributes["querysource.outcome"] == "error"
