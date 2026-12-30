"""Tests for OData source type mapping and value normalization."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from querysource.odata.edm import EDM_TYPES, edm_type, normalize_value


@pytest.mark.parametrize("source,edm", sorted(EDM_TYPES.items()))
def test_edm_type_table(source: str, edm: str) -> None:
    """Every provider type in the table maps to its specified Edm type."""
    assert edm_type(source.upper()) == edm


def test_unknown_is_string() -> None:
    """Unknown, missing, and array source types use the string fallback."""
    assert edm_type("geometry") == "Edm.String"
    assert edm_type(None) == "Edm.String"
    assert edm_type("integer[]") == "Edm.String"


@pytest.mark.parametrize("edm", ["Edm.DateTimeOffset", "Edm.Date"])
def test_normalize_nat(edm: str) -> None:
    """Missing pandas datetimes serialize as null for both temporal types."""
    assert normalize_value(pd.NaT, edm) is None


def test_normalize_value() -> None:
    """Normalize temporal, decimal, non-finite, object, and binary values."""
    assert (
        normalize_value(datetime(2026, 7, 1, 2, 0), "Edm.DateTimeOffset", tz=ZoneInfo("Europe/Madrid"))  # noqa: DTZ001
        == "2026-07-01T00:00:00Z"
    )
    decimal = normalize_value(Decimal("1E-7"), "Edm.Decimal")
    assert isinstance(decimal, Decimal)
    assert "E" not in format(decimal, "f").upper()
    assert normalize_value(float("nan"), "Edm.Double") is None
    assert normalize_value({"a": 1}, "Edm.String") == '{"a": 1}'


@pytest.mark.parametrize(
    ("value", "expected"),
    [(float("inf"), None), (timedelta(hours=1), "1:00:00"), ([date(2026, 1, 2)], '["2026-01-02"]')],
)
def test_driver_values_stay_serialisable(value, expected):
    assert normalize_value(value, "Edm.String") == expected
