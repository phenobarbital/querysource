"""Source type names to Edm primitive types, and JSON-ready value normalisation."""

from __future__ import annotations

import base64
import json
import math
from datetime import date, datetime, time, timezone, tzinfo
from decimal import Decimal
from typing import Any
from uuid import UUID

EDM_STRING = "Edm.String"
EDM_TYPES: dict[str, str] = {
    "int2": "Edm.Int16",
    "smallint": "Edm.Int16",
    "int4": "Edm.Int32",
    "integer": "Edm.Int32",
    "int": "Edm.Int32",
    "int8": "Edm.Int64",
    "bigint": "Edm.Int64",
    "int64": "Edm.Int64",
    "float4": "Edm.Double",
    "float8": "Edm.Double",
    "float": "Edm.Double",
    "float64": "Edm.Double",
    "double precision": "Edm.Double",
    "numeric": "Edm.Decimal",
    "decimal": "Edm.Decimal",
    "bignumeric": "Edm.Decimal",
    "money": "Edm.Decimal",
    "bool": "Edm.Boolean",
    "boolean": "Edm.Boolean",
    "date": "Edm.Date",
    "timestamp": "Edm.DateTimeOffset",
    "timestamptz": "Edm.DateTimeOffset",
    "datetime": "Edm.DateTimeOffset",
    "time": "Edm.TimeOfDay",
    "timetz": "Edm.TimeOfDay",
    "uuid": "Edm.Guid",
    "bytea": "Edm.Binary",
    "bytes": "Edm.Binary",
}


def edm_type(source_type: str | None) -> str:
    """Map a provider type name to an Edm primitive type; None or unknown gives Edm.String."""
    if not source_type:
        return EDM_STRING
    normalized = source_type.strip().lower()
    if normalized.endswith("[]"):
        return EDM_STRING
    return EDM_TYPES.get(normalized, EDM_STRING)


def parse_timestamp(value: Any) -> Any:
    """Return a datetime for ISO timestamp text (as cached rows carry it), else the value unchanged."""
    if isinstance(value, str) and len(value) > 10:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return value
    return value


def normalize_value(value: Any, edm: str, *, tz: tzinfo = timezone.utc) -> Any:
    """Return a JSON-ready value for the Edm type.

    Args:
        value: Raw value from a result row.
        edm: Edm type of the property.
        tz: Zone in which a naive datetime is interpreted.

    Returns:
        None for None/NaN/NaT; ISO text for dates and times; Decimal in plain notation; JSON text for
        dict and list; base64url text for bytes; the value unchanged otherwise.
    """
    if edm == "Edm.DateTimeOffset":
        value = parse_timestamp(value)
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, datetime):
        if value != value:  # pandas NaT is a datetime that cannot be converted between zones.
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            value = value.replace(tzinfo=tz)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        return Decimal(format(value, "f"))
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    if isinstance(value, (str, int, float)):
        return value
    item = getattr(value, "item", None)  # numpy scalars
    if callable(item):
        return normalize_value(item(), edm, tz=tz)
    return str(value)  # intervals, ranges and other driver types
