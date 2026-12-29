"""One invocation and one terminal usage event per HTTP query."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from time import monotonic
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from navigator_auth.conf import AUTH_API_KEY_IDENTITY_KEY
from opentelemetry import metrics

from ..auth.user_filter import session_userinfo

_logger = logging.getLogger(__name__)
_meter = metrics.get_meter("querysource")
_calls = _meter.create_counter("querysource.query.calls", unit="{call}")
_duration = _meter.create_histogram("querysource.query.duration", unit="s")
Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def _identifier(value: object) -> str:
    """Keep SQL, free text, controls and unbounded identifiers out of logs."""
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", value) else "-"


async def _write_usage(audit: Any, fields: dict[str, str | int], message: str) -> None:
    """Borrow navigator-auth's primary writer and bounded OTLP queue.

    AuditLog.log projects ALLOW/DENY only. An execution error is not an
    authorization denial. Send a distinct event to the same sink in OTEL
    mode, without creating an exporter or changing the shared AuditLog.
    """
    if audit is None:
        _logger.info("%s", message)
        return
    outcome = str(fields["querysource.outcome"])
    actor = SimpleNamespace(id=fields.get("user.id"), username=fields.get("user.id", "-"))
    record = SimpleNamespace(rule="query_usage", response=message)
    tenant = fields.get("querysource.tenant")
    sink = getattr(audit, "_otel", None)
    if sink is None:
        await audit.log(record, outcome.upper(), actor, tenant=tenant)
        return
    try:
        sink.offer("QuerySource query usage", 9 if outcome == "success" else 17, fields)
    except Exception as exc:
        _logger.warning("QS OTLP export failed (%s)", type(exc).__name__)
    if audit._family != "otel":
        async with asyncio.timeout(5):
            await audit._log_primary(record, outcome.upper(), actor, tenant=tenant)


async def _finish(request: web.Request, operation: str, slug: str, status: int, elapsed: float) -> None:
    """Record a bounded metric series and a separate per-query audit record."""
    success = 200 <= status < 400 and not request.get("qs_execution_error")
    labels = {
        "querysource.operation": operation,
        "querysource.outcome": "success" if success else "error",
        "querysource.cache": request.get("qs_cache_status", "unknown"),
    }
    try:
        _calls.add(1, labels)
        _duration.record(elapsed, labels)
    except Exception as exc:
        _logger.warning("QS metrics failed (%s)", type(exc).__name__)

    fields: dict[str, str | int] = {
        "event.name": "querysource.query.usage",
        **labels,
        "http.request.method": request.method,
        "http.response.status_code": status,
        "querysource.duration_ms": round(elapsed * 1000),
        "querysource.slug": slug,
    }
    tenant = _identifier(request.get("qs_tenant"))
    if tenant != "-":
        fields["querysource.tenant"] = tenant
    actor = session_userinfo(request.get("user_session")).get("user_id")
    if isinstance(actor, (int, str)) and re.fullmatch(r"[0-9]{1,19}", str(actor)):
        fields["user.id"] = str(actor)
    capabilities = request.get("qs_capabilities")
    if (
        isinstance(capabilities, (frozenset, set))
        and capabilities
        and all(
            isinstance(capability, str) and re.fullmatch(r"slug:multi_[a-z0-9_]+", capability)
            for capability in capabilities
        )
    ):
        fields["querysource.capabilities"] = ",".join(
            sorted(capability.split(":", 1)[1] for capability in capabilities)
        )
    identity = request.get(AUTH_API_KEY_IDENTITY_KEY)
    if isinstance(identity, tuple) and len(identity) == 2:
        device = _identifier(identity[1])
        if device != "-":
            fields["querysource.api_key.device"] = device
    message = " ".join(f"{key}={value}" for key, value in fields.items())
    audit = getattr(request.app.get("abac"), "_auditlog", None) or getattr(request.app.get("auth"), "_auditlog", None)
    await _write_usage(audit, fields, message)


def query_middleware(operations: Mapping[Handler, str]) -> Callable[[web.Request, Handler], Awaitable[web.StreamResponse]]:
    """Observe only registered execution handlers, including their auth failures."""

    @web.middleware
    async def observe(request: web.Request, handler: Handler) -> web.StreamResponse:
        """Preserve the response or exception even if telemetry fails."""
        endpoint = request.match_info.handler
        operation = operations.get(endpoint)
        if operation is None:
            return await handler(request)
        slug = _identifier(request.match_info.get("slug", "").split(":", 1)[0])
        started = monotonic()
        _logger.info("QS invocation operation=%s method=%s slug=%s", operation, request.method, slug)
        status = 500
        try:
            # navigator-auth also supports URL credentials. QS accepts the
            # header only, even when the host omitted the API key backend.
            if operation != "odata":
                keys = request.headers.getall("X-API-KEY", [])
                if "apikey" in request.query or (keys and not getattr(endpoint, "__allow_apikeys__", False)):
                    raise web.HTTPForbidden()
                if keys and (len(keys) != 1 or not keys[0].strip()):
                    raise web.HTTPUnauthorized()
            response = await handler(request)
            status = response.status
            return response
        except web.HTTPException as exc:
            status = exc.status
            raise
        except asyncio.CancelledError:
            status = 499
            raise
        finally:
            try:
                if operation == "odata":
                    slug = _identifier(request.get("qs_odata_slug"))
                await _finish(request, operation, slug, status, monotonic() - started)
            except Exception as exc:
                _logger.warning("QS usage audit failed (%s)", type(exc).__name__)

    return observe
