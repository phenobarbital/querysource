"""Throwaway OData v4 endpoint for the FEAT-188 Power BI spikes. Synthetic data only."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from urllib.parse import urlencode

from aiohttp import BasicAuth, web
from lxml import etree
from multidict import CIMultiDict

logger = logging.getLogger("odata_spike")
PAGE_SIZE = 6
ODATA_JSON = "application/json;odata.metadata=minimal;charset=utf-8"
SETTINGS = web.AppKey("settings", dict[str, str])
VERSION_HEADER = {"OData-Version": "4.0"}
EDMX = "http://docs.oasis-open.org/odata/ns/edmx"
EDM = "http://docs.oasis-open.org/odata/ns/edm"
DATE_LITERAL = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
TIMESTAMP_LITERAL = DATE_LITERAL + r"T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})"
RANGE_FILTER = re.compile(r"(created_at_date|created_at)\s+ge\s+(\S+)\s+and\s+\1\s+lt\s+(\S+)")


def settings() -> dict[str, str]:
    """Return the three required settings; raise RuntimeError naming a missing one."""
    config = {}
    for name in ("ODATA_SPIKE_KEY", "ODATA_SPIKE_BASE_URL", "ODATA_SPIKE_AUTHORIZATION_URI"):
        value = os.environ.get(name)
        if not value:
            raise RuntimeError(f"Missing required setting {name}")
        config[name] = value
    config["ODATA_SPIKE_BASE_URL"] = config["ODATA_SPIKE_BASE_URL"].removesuffix("/")
    return config


def rows() -> list[dict]:
    """Build 12 events spaced eight hours apart starting on 2026-01-01 UTC."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = []
    for index in range(12):
        timestamp = start + timedelta(hours=index * 8)
        result.append(
            {
                "id": index + 1,
                "created_at": timestamp.isoformat().replace("+00:00", "Z"),
                "created_at_date": timestamp.date().isoformat(),
                "amount": (index + 1) * 1.25,
            }
        )
    return result


def unverified_claims(token: str) -> dict:
    """Decode only aud, tid, scp and appid from the JWT payload without verifying it."""
    try:
        _, payload, _ = token.split(".")
        padded = payload + "=" * (-len(payload) % 4)
        claims = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
    except (ValueError, RecursionError):
        return {}
    if not isinstance(claims, dict):
        return {}
    selected = {name: claims[name] for name in ("aud", "tid", "scp", "appid") if isinstance(claims.get(name), str)}
    audience = claims.get("aud")
    if isinstance(audience, list) and all(isinstance(item, str) for item in audience):
        selected["aud"] = audience
    return selected


def _redact(value: str, secrets: tuple[str, ...]) -> str:
    """Remove any known credential from a diagnostic value."""
    for secret in secrets:
        value = value.replace(secret, "[redacted]")
    return value


@web.middleware
async def credentials(request: web.Request, handler: Callable[[web.Request], Awaitable[web.Response]]) -> web.Response:
    """Log the request and accept the spike's Basic password or any non-empty bearer."""
    config = request.app[SETTINGS]
    key = config["ODATA_SPIKE_KEY"]
    authorization = request.headers.get("Authorization", "")
    scheme, _, value = authorization.strip().partition(" ")
    mechanism = scheme.lower()
    credential = value.strip()
    secrets = tuple(secret for secret in (authorization, credential, key) if secret)
    options = [
        (_redact(name, secrets), _redact(option, secrets))
        for name, option in request.query.items()
        if name.startswith("$")
    ]
    logger.info("path=%r options=%r", _redact(request.path, secrets), options)
    kind = mechanism if mechanism in ("basic", "bearer") else "other" if mechanism else "none"
    logger.info("authorization_scheme=%s", kind)

    if mechanism == "bearer" and credential:
        claims = {
            name: [_redact(item, secrets) for item in claim] if isinstance(claim, list) else _redact(claim, secrets)
            for name, claim in unverified_claims(credential).items()
        }
        logger.info("authentication=bearer unverified_claims=%r", claims)
        return await handler(request)
    if mechanism == "basic":
        try:
            password = BasicAuth.decode(authorization.strip(), encoding="utf-8").password
        except ValueError:
            pass
        else:
            if compare_digest(password.encode("utf-8"), key.encode("utf-8")):
                logger.info("authentication=basic")
                return await handler(request)
    challenge = f'Bearer authorization_uri="{config["ODATA_SPIKE_AUTHORIZATION_URI"]}"'
    headers = CIMultiDict({**VERSION_HEADER, "WWW-Authenticate": challenge})
    if os.environ.get("ODATA_SPIKE_BASIC_CHALLENGE") == "1":
        headers.add("WWW-Authenticate", 'Basic realm="odata"')
    logger.info("status=401")
    raise web.HTTPUnauthorized(headers=headers)


def _json_response(payload: dict) -> web.Response:
    """Encode an OData v4 JSON response."""
    return web.Response(text=json.dumps(payload), headers={**VERSION_HEADER, "Content-Type": ODATA_JSON})


async def service_document(request: web.Request) -> web.Response:
    """Return the service document for the synthetic Events set."""
    base_url = request.app[SETTINGS]["ODATA_SPIKE_BASE_URL"]
    return _json_response(
        {
            "@odata.context": f"{base_url}/$metadata",
            "value": [{"name": "Events", "kind": "EntitySet", "url": "Events"}],
        }
    )


async def metadata(request: web.Request) -> web.Response:
    """Return the CSDL schema for the Events entity set."""
    root = etree.Element(f"{{{EDMX}}}Edmx", nsmap={"edmx": EDMX}, Version="4.0")
    services = etree.SubElement(root, f"{{{EDMX}}}DataServices")
    schema = etree.SubElement(services, f"{{{EDM}}}Schema", nsmap={None: EDM}, Namespace="Spike")
    event = etree.SubElement(schema, f"{{{EDM}}}EntityType", Name="Event")
    key = etree.SubElement(event, f"{{{EDM}}}Key")
    etree.SubElement(key, f"{{{EDM}}}PropertyRef", Name="id")
    for name, edm_type in (
        ("id", "Edm.Int64"),
        ("created_at", "Edm.DateTimeOffset"),
        ("created_at_date", "Edm.Date"),
    ):
        etree.SubElement(event, f"{{{EDM}}}Property", Name=name, Type=edm_type, Nullable="false")
    etree.SubElement(event, f"{{{EDM}}}Property", Name="amount", Type="Edm.Decimal", Nullable="false", Scale="2")
    container = etree.SubElement(schema, f"{{{EDM}}}EntityContainer", Name="Service")
    etree.SubElement(container, f"{{{EDM}}}EntitySet", Name="Events", EntityType="Spike.Event")
    return web.Response(
        body=etree.tostring(root, encoding="UTF-8"), content_type="application/xml", headers=VERSION_HEADER
    )


def _filtered_rows(data: list[dict], expression: str) -> list[dict]:
    """Apply a half-open date or timestamp range when both literals are valid."""
    match = RANGE_FILTER.fullmatch(expression.strip())
    if not match:
        return data
    field, lower, upper = match.groups()
    literal = DATE_LITERAL if field == "created_at_date" else TIMESTAMP_LITERAL
    if not all(re.fullmatch(literal, bound) for bound in (lower, upper)):
        return data
    try:
        start, end = datetime.fromisoformat(lower), datetime.fromisoformat(upper)
    except ValueError:
        return data
    return [row for row in data if start <= datetime.fromisoformat(row[field]) < end]


async def events(request: web.Request) -> web.Response:
    """Return one page of filtered Events and a continuation when more rows remain."""
    base_url = request.app[SETTINGS]["ODATA_SPIKE_BASE_URL"]
    expression = request.query.get("$filter")
    data = rows()
    if expression is not None:
        data = _filtered_rows(data, expression)
    try:
        offset = int(request.query.get("$skiptoken", "0"))
        if offset < 0:
            raise ValueError
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid $skiptoken", headers=VERSION_HEADER) from None

    end = offset + PAGE_SIZE
    payload = {"@odata.context": f"{base_url}/$metadata#Events", "value": data[offset:end]}
    if end < len(data):
        options = {"$skiptoken": str(end)}
        if expression is not None:
            options["$filter"] = expression
        payload["@odata.nextLink"] = f"{base_url}/Events?{urlencode(options, safe='$')}"
    return _json_response(payload)


def build_app() -> web.Application:
    """Configure the middleware and register the service root, metadata and Events routes."""
    app = web.Application(middlewares=[credentials])
    app[SETTINGS] = settings()
    app.router.add_get("/odata", service_document)
    app.router.add_get("/odata/", service_document)
    app.router.add_get("/odata/$metadata", metadata)
    app.router.add_get("/odata/Events", events)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(build_app(), port=int(os.environ.get("PORT", "8080")), access_log=None)
