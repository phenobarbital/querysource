"""CSDL $metadata and the service document."""

from __future__ import annotations

from collections.abc import Sequence

from lxml import etree

from .schema import EntitySchema

EDMX_NS = "http://docs.oasis-open.org/odata/ns/edmx"
EDM_NS = "http://docs.oasis-open.org/odata/ns/edm"
CONTAINER = "Container"


def build_metadata(schemas: Sequence[EntitySchema], *, namespace: str) -> bytes:
    """Return CSDL XML (UTF-8 with XML declaration) for the given schemas.

    One EntityType named "<entity_set>Type" with Key/PropertyRef and one Property per schema
    property, and one EntityContainer "Container" with one EntitySet each.
    """
    root = etree.Element(f"{{{EDMX_NS}}}Edmx", nsmap={"edmx": EDMX_NS}, Version="4.0")
    services = etree.SubElement(root, f"{{{EDMX_NS}}}DataServices")
    schema_el = etree.SubElement(services, f"{{{EDM_NS}}}Schema", nsmap={None: EDM_NS}, Namespace=namespace)

    for schema in sorted(schemas, key=lambda item: item.entity_set):
        entity_type = etree.SubElement(schema_el, f"{{{EDM_NS}}}EntityType", Name=f"{schema.entity_set}Type")
        key = etree.SubElement(entity_type, f"{{{EDM_NS}}}Key")
        key_names = set(schema.key)
        for key_name in schema.key:
            etree.SubElement(key, f"{{{EDM_NS}}}PropertyRef", Name=key_name)

        for prop in schema.properties:
            attributes = {
                "Name": prop.name,
                "Type": prop.edm_type,
                "Nullable": str(prop.name not in key_names and prop.nullable).lower(),
            }
            if prop.edm_type == "Edm.Decimal":
                if prop.precision is not None:
                    attributes["Precision"] = str(prop.precision)
                attributes["Scale"] = str(prop.scale) if prop.scale is not None else "variable"
            elif prop.edm_type == "Edm.DateTimeOffset":
                attributes["Precision"] = str(prop.precision) if prop.precision is not None else "6"
            etree.SubElement(entity_type, f"{{{EDM_NS}}}Property", **attributes)

    container = etree.SubElement(schema_el, f"{{{EDM_NS}}}EntityContainer", Name=CONTAINER)
    for schema in sorted(schemas, key=lambda item: item.entity_set):
        etree.SubElement(
            container,
            f"{{{EDM_NS}}}EntitySet",
            Name=schema.entity_set,
            EntityType=f"{namespace}.{schema.entity_set}Type",
        )

    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def build_service_document(schemas: Sequence[EntitySchema], *, base_url: str) -> dict:
    """Return the OData service document for the given schemas."""
    return {
        "@odata.context": f"{base_url}/$metadata",
        "value": [
            {"name": schema.entity_set, "kind": "EntitySet", "url": schema.entity_set}
            for schema in sorted(schemas, key=lambda item: item.entity_set)
        ],
    }
