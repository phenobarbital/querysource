"""Tests for OData paging, projections and response serialization."""

import json
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest

from querysource.odata import payload
from querysource.odata.errors import ODataError
from querysource.odata.schema import EdmProperty, EntitySchema


@pytest.fixture
def schema():
    """Return a simple keyed entity."""
    props = (
        EdmProperty(name="sale_id", column="sale_id", edm_type="Edm.Int64", nullable=False),
        EdmProperty(name="note", column="note", edm_type="Edm.String"),
    )
    return EntitySchema(
        entity_set="Sales", slug="sales", properties=props, key=("sale_id",), revision="r1", source="declared"
    )


def test_context_url_select(schema):
    assert payload.context_url("https://h.test/odata", schema, ["sale_id", "note"]).endswith("#Sales(sale_id,note)")


def test_skiptoken_roundtrip_and_mismatch(schema):
    order = [("sale_id", False)]
    token = payload.encode_skiptoken(10, schema, {"$filter": "sale_id gt 1"}, order)
    assert payload.decode_skiptoken(token, schema, {"$filter": "sale_id gt 1"}, order) == 10
    with pytest.raises(ODataError) as error:
        payload.decode_skiptoken(token, schema, {"$filter": "sale_id gt 2"}, order)
    assert error.value.kind == "parse" and error.value.target == "$skiptoken"


def test_odata_token_scope(schema):
    order = [("sale_id", False)]
    query = {"$top": "12"}
    token = payload.encode_skiptoken(10, schema, query, order)
    for changed_schema, changed_query, changed_order, changed_token in [
        (schema.model_copy(update={"revision": "r2"}), query, order, token),
        (schema.model_copy(update={"entity_set": "Other"}), query, order, token),
        (schema, query, [("sale_id", True)], token),
        (schema, query, order, "garbage!"),
        (schema, query, order, payload.encode_skiptoken(0, schema, query, order)),
        (schema, query, order, payload.encode_skiptoken(-1, schema, query, order)),
        (schema, query, order, payload.encode_skiptoken(12, schema, query, order)),
    ]:
        with pytest.raises(ODataError):
            payload.decode_skiptoken(changed_token, changed_schema, changed_query, changed_order)


def test_page_window():
    assert payload.page_window(None, 0, 0, 5) == (0, 5, 6)
    assert payload.page_window(7, 3, 5, 5) == (8, 2, 3)
    assert payload.page_window(0, 0, 0, 5) == (0, 0, 1)
    assert payload.page_window(None, 2**63 - 1, 0, 5) == (2**63 - 1, 5, 6)
    with pytest.raises(ODataError, match="requested window") as error:
        payload.page_window(None, 2**63, 0, 5)
    assert error.value.target == "$skip"

    with pytest.raises(ODataError, match="requested window") as error:
        payload.page_window(None, 2**63 - 1, 1, 5)
    assert error.value.target == "$skip"


def test_effective_order(schema):
    assert payload.effective_order(schema, [("note", True), ("note", False)]) == [("note", True), ("sale_id", False)]
    synthetic = schema.model_copy(update={"key": ("__rowid",), "stable_order": ("note", "sale_id")})
    assert payload.effective_order(synthetic, [("sale_id", True)]) == [("sale_id", True), ("note", False)]


def test_empty_collection_is_200(schema):
    body = payload.build_collection(
        [], schema, base_url="https://h.test/odata", select=None, first_rowid=0, next_link=None
    )
    response = payload.json_response(body)
    assert response.status == 200 and json.loads(response.text) == {
        "@odata.context": "https://h.test/odata/$metadata#Sales",
        "value": [],
    }
    assert response.headers["OData-Version"] == "4.0"
    assert response.headers["Content-Type"] == payload.ODATA_JSON


def test_virtual_projection(schema):
    props = (
        EdmProperty(name="created", column="created", edm_type="Edm.DateTimeOffset"),
        EdmProperty(name="created_date", column="created", edm_type="Edm.Date", virtual=True),
        EdmProperty(name="__rowid", column="__rowid", edm_type="Edm.Int64", virtual=True),
    )
    schema = schema.model_copy(
        update={"properties": props, "partition_column": "created", "timezone": "America/New_York"}
    )
    rows = [{"created": datetime(2025, 1, 1, 2, tzinfo=timezone.utc)}] * 2
    body = payload.build_collection(
        rows, schema, base_url="https://h.test/odata", select=["created_date", "__rowid"], first_rowid=7, next_link=None
    )
    assert body["value"] == [{"created_date": "2024-12-31", "__rowid": 7}, {"created_date": "2024-12-31", "__rowid": 8}]


@pytest.mark.parametrize("select", [None, ["created_date"]])
def test_missing_partition_timestamp(schema: EntitySchema, select: list[str] | None) -> None:
    """A missing partition timestamp leaves both projections null without losing valid rows."""
    props = (
        EdmProperty(name="created", column="created", edm_type="Edm.DateTimeOffset"),
        EdmProperty(name="created_date", column="created", edm_type="Edm.Date", virtual=True),
    )
    schema = schema.model_copy(
        update={"properties": props, "partition_column": "created", "timezone": "America/New_York"}
    )
    rows = [{"created": pd.NaT}, {"created": pd.Timestamp("2025-01-01T02:00:00Z")}]
    body = payload.build_collection(
        rows, schema, base_url="https://h.test/odata", select=select, first_rowid=1, next_link=None
    )
    expected = [{"created_date": None}, {"created_date": "2024-12-31"}]
    if select is None:
        expected[0]["created"] = None
        expected[1]["created"] = "2025-01-01T02:00:00Z"
    assert body["value"] == expected


def test_next_link_is_clean(schema):
    link = payload.next_link(
        "https://h.test/odata",
        schema,
        {"$filter": "note eq 'a b'", "$skip": "3", "apikey": "secret", "$count": "false"},
        "abc",
    )
    parts = urlsplit(link)
    assert parts.path == "/odata/Sales"
    assert parse_qs(parts.query) == {"$filter": ["note eq 'a b'"], "$skip": ["3"], "$count": ["false"], "$skiptoken": ["abc"]}


def test_decimal_and_error_headers():
    response = payload.json_response({"value": [Decimal("1E+6"), Decimal("0.0000001")]})
    assert response.text == '{"value":[1000000,0.0000001]}'
    error = payload.error_response(
        ODataError("unauthorized", "Authentication required"), headers={"WWW-Authenticate": "Bearer"}
    )
    assert error.status == 401 and error.headers["WWW-Authenticate"] == "Bearer"


def test_next_link_token_survives_count_and_format():
    """A continuation built by next_link must validate against its own token."""
    from urllib.parse import parse_qsl, urlsplit

    schema = EntitySchema(
        entity_set="Sales",
        slug="sales",
        properties=(EdmProperty(name="id", column="id", edm_type="Edm.Int64", nullable=False),),
        key=("id",),
        revision="r1",
        source="declared",
    )
    query = {"$count": "false", "$format": "json"}
    order = [("id", False)]
    token = payload.encode_skiptoken(5, schema, query, order)
    link = payload.next_link("https://example.test/odata", schema, query, token)
    followed = dict(parse_qsl(urlsplit(link).query))
    assert payload.decode_skiptoken(followed["$skiptoken"], schema, followed, order) == 5


@pytest.mark.parametrize("cached", ["2026-01-02T02:00:00+00:00", "2026-01-02T02:00:00Z", "2026-01-02T02:00:00"])
def test_cached_timestamp_strings_are_normalised(cached):
    """Rows from the result cache carry timestamps as text; dates must still derive in the schema zone."""
    schema = EntitySchema(
        entity_set="S",
        slug="s",
        properties=(
            EdmProperty(name="ts", column="ts", edm_type="Edm.DateTimeOffset"),
            EdmProperty(name="ts_date", column="ts", edm_type="Edm.Date", virtual=True),
        ),
        key=("ts",),
        partition_column="ts",
        timezone="America/New_York",
        revision="r1",
        source="declared",
    )
    body = payload.build_collection(
        [{"ts": cached}], schema, base_url="x", select=None, first_rowid=0, next_link=None
    )
    row = body["value"][0]
    # Text without an offset is read in the schema zone (UTC-5 here); offset text is converted to it.
    expected = ("2026-01-02T07:00:00Z", "2026-01-02")
    if cached.endswith(("Z", "+00:00")):
        expected = ("2026-01-02T02:00:00Z", "2026-01-01")
    assert (row["ts"], row["ts_date"]) == expected
