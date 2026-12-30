"""OData grammar, query-option validation, and qsurl IR integration tests."""

import json
from pathlib import Path

import pytest
from multidict import MultiDict

from querysource.odata.errors import ODataError
from querysource.odata.parser import parse_filter, parse_query_options
from querysource.odata.schema import EdmProperty, EntitySchema
from querysource.qsurl import capabilities as caps
from querysource.qsurl.translate import split

CORPUS = json.loads((Path(__file__).with_name("corpus.json")).read_text(encoding="utf-8"))


@pytest.fixture
def schema() -> EntitySchema:
    """Define one saved query with a physical timestamp and its virtual date."""
    props = (
        EdmProperty(name="sale_id", column="sale_id", edm_type="Edm.Int64", nullable=False),
        EdmProperty(name="note", column="note", edm_type="Edm.String"),
        EdmProperty(name="created_at", column="created_at", edm_type="Edm.DateTimeOffset"),
        EdmProperty(name="created_at_date", column="created_at", edm_type="Edm.Date", virtual=True),
    )
    return EntitySchema(
        entity_set="Sales",
        slug="sales",
        properties=props,
        key=("sale_id",),
        partition_column="created_at",
        revision="r1",
        source="declared",
    )


@pytest.mark.parametrize("case", CORPUS, ids=lambda c: c["filter"][:40])
def test_filter_corpus(schema: EntitySchema, case: dict) -> None:
    """Compare supported filter forms and failures to the corpus."""
    if "error" in case:
        with pytest.raises(ODataError) as err:
            parse_filter(schema, case["filter"])
        assert (err.value.kind, err.value.target) == (case["error"], "$filter")
    else:
        assert parse_filter(schema, case["filter"]) == case["ir"]


def test_or_chain_to_in(schema: EntitySchema) -> None:
    """Require membership and OR capabilities only when present in the lowered filter."""
    ir = parse_query_options(schema, {"$filter": "sale_id eq 1 or sale_id eq 2"})
    assert ir["requires"] == [caps.FILTER, caps.IN_LIST]
    ir = parse_query_options(schema, {"$filter": "sale_id eq 1 or sale_id eq 2 or sale_id eq null"})
    assert ir["requires"] == [caps.FILTER, caps.OR, caps.IN_LIST, caps.NULL_CHECK]


def test_tolower_text_ops(schema: EntitySchema) -> None:
    """Emit the text capability after lowering case calls."""
    ir = parse_query_options(schema, {"$filter": "contains(tolower(note),'a')"})
    assert ir["filter"] == {"and": [{"column": "note", "expression": "icontains", "value": "a"}]}
    assert ir["requires"] == [caps.FILTER, caps.TEXT_MATCH]


@pytest.mark.parametrize(
    ("literal", "value", "dtype"),
    [
        ("2022-08-17", "2022-08-17", "date"),
        ("2022-08-17T05:10:00Z", "2022-08-17T05:10:00+00:00", "datetime"),
        ("2022-08-17T05:10:00+03:30", "2022-08-17T01:40:00+00:00", "datetime"),
    ],
)
def test_date_literals_dtype(schema: EntitySchema, literal: str, value: str, dtype: str) -> None:
    """Keep date text; write a datetime as the same instant in the slug's zone (UTC here)."""
    assert parse_filter(schema, f"created_at eq {literal}") == {
        "and": [{"column": "created_at", "expression": "==", "value": value, "dtype": dtype}]
    }


@pytest.mark.parametrize(
    ("literal", "value"),
    [
        ("2024-01-15T12:00:00Z", "2024-01-15T07:00:00-05:00"),
        ("2024-07-15T12:00:00Z", "2024-07-15T08:00:00-04:00"),
        ("2024-03-10T07:30:00Z", "2024-03-10T03:30:00-04:00"),
        ("2024-01-15T12:00:00.250+02:00", "2024-01-15T05:00:00.250000-05:00"),
        ("2024-01-15T12:00:00.0000001+02:00", "2024-01-15T05:00:00.0000001-05:00"),
    ],
)
def test_datetime_literal_in_slug_zone(schema: EntitySchema, literal: str, value: str) -> None:
    """A datetime literal reaches the IR as local time of the slug's zone, across daylight saving."""
    local = schema.model_copy(update={"timezone": "America/New_York"})
    assert parse_filter(local, f"created_at ge {literal}") == {
        "and": [{"column": "created_at", "expression": ">=", "value": value, "dtype": "datetime"}]
    }
    for condition in (
        f"created_at in ({literal}, {literal})",
        f"created_at eq {literal} or created_at eq {literal}",
    ):
        assert parse_filter(local, condition) == {
            "and": [{"column": "created_at", "expression": "==", "value": [value, value], "dtype": "datetime"}]
        }


@pytest.mark.parametrize(
    ("condition", "operators", "values"),
    [
        (
            "created_at_date ge 2024-03-10 and created_at_date lt 2024-03-11",
            (">=", "<"),
            ("2024-03-10T00:00:00-05:00", "2024-03-11T00:00:00-04:00"),
        ),
        (
            "created_at_date eq 2024-11-03",
            (">=", "<"),
            ("2024-11-03T00:00:00-04:00", "2024-11-04T00:00:00-05:00"),
        ),
        ("created_at_date gt 2024-03-10", (">=",), ("2024-03-11T00:00:00-04:00",)),
        ("created_at_date le 2024-03-10", ("<",), ("2024-03-11T00:00:00-04:00",)),
    ],
)
def test_partition_date_rewrite(
    schema: EntitySchema, condition: str, operators: tuple[str, ...], values: tuple[str, ...]
) -> None:
    """Compute each local midnight independently on both DST transitions."""
    local = schema.model_copy(update={"timezone": "America/New_York"})
    assert parse_filter(local, condition) == {
        "and": [
            {"column": "created_at", "expression": op, "value": value, "dtype": "datetime"}
            for op, value in zip(operators, values, strict=True)
        ]
    }


def test_physical_date_bounds(schema: EntitySchema) -> None:
    """Skip timestamp conversion when the underlying partition column is a date."""
    properties = tuple(
        prop.model_copy(update={"edm_type": "Edm.Date"}) if prop.name == "created_at" else prop
        for prop in schema.properties
    )
    date_schema = schema.model_copy(update={"properties": properties})
    assert parse_filter(date_schema, "created_at_date le 2024-02-29") == {
        "and": [{"column": "created_at", "expression": "<", "value": "2024-03-01", "dtype": "date"}]
    }


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("$expand", "items"),
        ("$apply", "aggregate"),
        ("$search", "text"),
        ("$compute", "sale_id"),
        ("$levels", "1"),
        ("$unknown", "1"),
        ("$count", "true"),
        ("$format", "xml"),
        ("$filter", "length(note) gt 1"),
        ("$orderby", "__rowid"),
        ("$orderby", "created_at_date,sale_id"),
    ],
)
def test_unsupported_options(schema: EntitySchema, name: str, value: str) -> None:
    """Return OData unsupported errors with the offending option as target."""
    with pytest.raises(ODataError) as err:
        parse_query_options(schema, {name: value})
    assert (err.value.kind, err.value.target) == ("unsupported", name)


@pytest.mark.parametrize("name", ["$select", "$filter", "$orderby"])
def test_unknown_property(schema: EntitySchema, name: str) -> None:
    """Reject unresolved property references before exposing an IR."""
    value = "unknown eq 1" if name == "$filter" else "unknown"
    with pytest.raises(ODataError) as err:
        parse_query_options(schema, {name: value})
    assert (err.value.kind, err.value.target) == ("parse", name)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("$top", "-1"),
        ("$top", "1.5"),
        ("$top", "1_000"),
        ("$skip", ""),
        ("$count", "TRUE"),
        ("$select", "sale_id,"),
        ("$orderby", "sale_id,"),
        ("$orderby", ""),
        ("$orderby", "sale_id sideways"),
    ],
)
def test_malformed_options(schema: EntitySchema, name: str, value: str) -> None:
    """Reject malformed windows, projections, order expressions, and booleans."""
    with pytest.raises(ODataError) as err:
        parse_query_options(schema, {name: value})
    assert (err.value.kind, err.value.target) == ("parse", name)


def test_duplicate_options(schema: EntitySchema) -> None:
    """Detect repeated HTTP system options and ignore custom options."""
    query = MultiDict([("$top", "1"), ("$top", "2")])
    with pytest.raises(ODataError) as err:
        parse_query_options(schema, query)
    assert (err.value.kind, err.value.target) == ("parse", "$top")
    ir = parse_query_options(schema, MultiDict([("top", "1"), ("top", "2")]))
    assert ir["limit"] is None


def test_odata_virtual_projection(schema: EntitySchema) -> None:
    """Request only the public date while projecting its physical timestamp."""
    ir = parse_query_options(schema, {"$select": "created_at_date"})
    assert ir["select"] == ["created_at_date"]
    assert ir["fields"] == ["created_at"]
    both = parse_query_options(schema, {"$select": "created_at_date,created_at"})
    assert both["select"] == ["created_at_date", "created_at"]
    assert both["fields"] == ["created_at"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("created_at_date desc", [{"column": "created_at", "order": "desc"}]),
        ("sale_id,created_at_date", [{"column": "sale_id", "order": "asc"}, {"column": "created_at", "order": "asc"}]),
    ],
)
def test_virtual_date_ordering(schema: EntitySchema, text: str, expected: list[dict]) -> None:
    """Translate a trailing virtual date sort key to the physical column and direction."""
    assert parse_query_options(schema, {"$orderby": text})["sort"] == expected


def test_split_accepts_ir(schema: EntitySchema) -> None:
    """Pass the parser IR directly to the production splitter."""
    ir = parse_query_options(
        schema,
        {
            "$select": "sale_id,created_at_date",
            "$filter": "sale_id eq 1 or sale_id eq 2",
            "$orderby": "sale_id asc,created_at_date desc",
            "$top": "12",
            "$skip": "0",
            "$count": "false",
            "$format": "json",
            "$skiptoken": "raw-token",
            "unused": "ignored",
        },
    )
    assert ir["skiptoken"] == "raw-token"
    assert ir["requires"] == [caps.SELECT, caps.FILTER, caps.IN_LIST, caps.SORT, caps.LIMIT, caps.OFFSET]
    conditions, plan = split(ir, frozenset(caps.ALL))
    assert conditions == {
        "fields": ["sale_id", "created_at"],
        "filter": {"sale_id": [1, 2]},
        "ordering": ["sale_id", "created_at DESC"],
        "_limit": 12,
        "_offset": 0,
    }
    assert plan.filter is None
