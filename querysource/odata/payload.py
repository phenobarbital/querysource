"""OData JSON payloads, the paging window and the continuation token."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from aiohttp import web

from .edm import normalize_value, parse_timestamp
from .errors import ODataError
from .schema import ROWID, EntitySchema

ODATA_JSON: str = "application/json;odata.metadata=minimal;charset=utf-8"
ODATA_HEADERS: dict[str, str] = {"OData-Version": "4.0"}
LINK_OPTIONS: tuple[str, ...] = ("$select", "$filter", "$orderby", "$top", "$skip", "$count", "$format")
MAX_OFFSET: int = 2**63 - 1


def context_url(base_url: str, schema: EntitySchema, select: Sequence[str] | None) -> str:
    """Return the collection context, including a selection when present."""
    suffix = f"({','.join(select)})" if select else ""
    return f"{base_url}/$metadata#{schema.entity_set}{suffix}"


def effective_order(schema: EntitySchema, sort: Sequence[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Complete client ordering with the source key or stable ordering."""
    result = []
    seen = set()
    for column, descending in sort:
        if column not in seen:
            result.append((column, descending))
            seen.add(column)
    for column in (schema.stable_order if ROWID in schema.key else schema.key):
        if column not in seen:
            result.append((column, False))
            seen.add(column)
    return result


def page_window(top: int | None, skip: int, returned: int, page_size: int) -> tuple[int, int, int]:
    """Return offset, maximum emitted rows, and fetch size including lookahead."""
    if skip + returned > MAX_OFFSET:
        raise ODataError("parse", "The requested window is out of range.", target="$skip")
    emit = page_size if top is None else min(page_size, max(0, top - returned))
    return skip + returned, emit, emit + 1


def _fingerprint(schema: EntitySchema, query: Mapping[str, str], order: Sequence[tuple[str, bool]]) -> str:
    """Hash the continuation's schema and supported query scope."""
    options = {key: value for key, value in query.items() if key in LINK_OPTIONS}
    data = json.dumps([schema.entity_set, schema.revision, order, options], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def encode_skiptoken(
    returned: int, schema: EntitySchema, query: Mapping[str, str], order: Sequence[tuple[str, bool]]
) -> str:
    """Encode a row count and its query fingerprint as base64url JSON."""
    data = json.dumps({"o": returned, "f": _fingerprint(schema, query, order)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(data.encode()).decode().rstrip("=")


def decode_skiptoken(
    token: str, schema: EntitySchema, query: Mapping[str, str], order: Sequence[tuple[str, bool]]
) -> int:
    """Return rows already emitted, rejecting invalid or mismatched tokens."""
    try:
        raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        value = json.loads(raw)
        offset = value["o"]
        if (
            type(offset) is not int
            or offset <= 0
            or offset > MAX_OFFSET
            or value["f"] != _fingerprint(schema, query, order)
            or ("$top" in query and offset >= int(query["$top"]))
        ):
            raise ValueError("invalid continuation")
        return offset
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError) as exc:
        raise ODataError("parse", "Invalid continuation token.", target="$skiptoken") from exc


def next_link(base_url: str, schema: EntitySchema, query: Mapping[str, str], token: str) -> str:
    """Build a continuation URL from the root and supported link options."""
    options = [(key, query[key]) for key in LINK_OPTIONS if key in query]
    options.append(("$skiptoken", token))
    return f"{base_url.rstrip('/')}/{quote(schema.entity_set, safe='')}?{urlencode(options)}"


def build_collection(
    rows: Sequence[Mapping[str, Any]],
    schema: EntitySchema,
    *,
    base_url: str,
    select: Sequence[str] | None,
    first_rowid: int,
    next_link: str | None,
) -> dict:
    """Build a projected, normalized OData collection."""
    zone = ZoneInfo(schema.timezone)
    selected = set(select) if select is not None else None
    result = []
    for index, row in enumerate(rows):
        item = {}
        for prop in schema.properties:
            if selected is not None and prop.name not in selected:
                continue
            if prop.name == ROWID and prop.virtual:
                value = first_rowid + index
            elif prop.virtual and schema.partition_column and prop.name == f"{schema.partition_column}_date":
                value = parse_timestamp(row.get(prop.column))
                # Leave NaT for normalize_value to serialize as null.
                if isinstance(value, datetime) and value == value:
                    if value.tzinfo is None or value.utcoffset() is None:
                        value = value.replace(tzinfo=zone)
                    value = value.astimezone(zone).date()
            else:
                value = row.get(prop.column)
            item[prop.name] = normalize_value(value, prop.edm_type, tz=zone)
        result.append(item)
    body = {"@odata.context": context_url(base_url, schema, select), "value": result}
    if next_link is not None:
        body["@odata.nextLink"] = next_link
    return body


def _json_value(value: Any) -> str:
    """Serialize JSON recursively while preserving Decimal as a plain number."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            return "null"
        return format(value, "f")
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(key) + ":" + _json_value(item) for key, item in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_json_value(item) for item in value) + "]"
    return json.dumps(value, allow_nan=False)


def json_response(body: dict, *, status: int = 200) -> web.Response:
    """Return an OData JSON response with the version header."""
    return web.Response(text=_json_value(body), status=status, headers={**ODATA_HEADERS, "Content-Type": ODATA_JSON})


def error_response(err: ODataError, *, headers: Mapping[str, str] | None = None) -> web.Response:
    """Return an OData error with any additional response headers."""
    response = json_response(err.to_dict(), status=err.status)
    if headers:
        response.headers.update(headers)
    return response
