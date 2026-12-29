"""Tests for OData CSDL and service document builders."""

from lxml import etree

from querysource.odata.csdl import EDM_NS, EDMX_NS, build_metadata, build_service_document
from querysource.odata.schema import EdmProperty, EntitySchema


def _schema(name: str = "Sales") -> EntitySchema:
    """Build a representative entity schema."""
    props = (
        EdmProperty(name="sale_id", column="sale_id", edm_type="Edm.Int64", nullable=True),
        EdmProperty(name="amount", column="amount", edm_type="Edm.Decimal", precision=18, scale=4),
        EdmProperty(name="created_at", column="created_at", edm_type="Edm.DateTimeOffset"),
    )
    return EntitySchema(
        entity_set=name,
        slug=name.lower(),
        properties=props,
        key=("sale_id",),
        revision="r1",
        source="declared",
    )


def test_metadata_xml() -> None:
    """Emit valid CSDL entity types, keys, properties, and entity sets."""
    root = etree.fromstring(build_metadata([_schema()], namespace="QuerySource"))
    namespaces = {"e": EDM_NS, "edmx": EDMX_NS}

    assert root.tag == f"{{{EDMX_NS}}}Edmx"
    assert root.get("Version") == "4.0"
    assert root.xpath("//e:EntityType[@Name='SalesType']/e:Key/e:PropertyRef/@Name", namespaces=namespaces) == [
        "sale_id"
    ]
    assert root.xpath("//e:EntitySet[@Name='Sales']/@EntityType", namespaces=namespaces) == ["QuerySource.SalesType"]
    assert root.xpath("//e:Property[@Name='sale_id']/@Nullable", namespaces=namespaces) == ["false"]
    assert root.xpath("//e:Property[@Name='amount']/@Precision", namespaces=namespaces) == ["18"]
    assert root.xpath("//e:Property[@Name='amount']/@Scale", namespaces=namespaces) == ["4"]
    assert root.xpath("//e:Property[@Name='created_at']/@Precision", namespaces=namespaces) == ["6"]


def test_metadata_defaults_and_empty_container() -> None:
    """Use variable decimal scale and retain a valid container with no schemas."""
    schema = _schema()
    schema = schema.model_copy(
        update={
            "properties": (schema.properties[0], EdmProperty(name="amount", column="amount", edm_type="Edm.Decimal"))
        }
    )
    root = etree.fromstring(build_metadata([schema], namespace="QuerySource"))
    namespaces = {"e": EDM_NS}
    assert root.xpath("//e:Property[@Name='amount']/@Scale", namespaces=namespaces) == ["variable"]

    empty = etree.fromstring(build_metadata([], namespace="QuerySource"))
    assert empty.xpath("//e:EntityContainer[@Name='Container']", namespaces=namespaces)
    assert empty.xpath("//e:EntitySet", namespaces=namespaces) == []


def test_service_document() -> None:
    """List entity sets by name with relative URLs and the configured metadata root."""
    document = build_service_document([_schema("B"), _schema("A")], base_url="https://h.test/odata")

    assert document["@odata.context"] == "https://h.test/odata/$metadata"
    assert [value["name"] for value in document["value"]] == ["A", "B"]
    assert [value["url"] for value in document["value"]] == ["A", "B"]
