# TASK-986: CSDL $metadata and service document builders

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-984
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5. Pure builders for the two discovery documents Power BI always requests.

---

## Scope

- Implement `build_metadata(schemas, *, namespace) -> bytes` with `lxml`.
- Implement `build_service_document(schemas, *, base_url) -> dict`.
- Tests `test_metadata_xml` and `test_service_document`.

**NOT in scope**: HTTP responses and visibility (TASK-991), Capabilities annotations (excluded by the spec).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/csdl.py` | CREATE | Builders |
| `tests/odata/test_csdl.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from collections.abc import Sequence
from lxml import etree                                   # dependency: pyproject.toml "lxml>=5.3.0" (line 52)
from querysource.odata.schema import EdmProperty, EntitySchema   # created by TASK-984
```

### Existing Signatures to Use
```python
# querysource/odata/schema.py (created by TASK-984; fields fixed by spec §2 Data Models)
class EdmProperty(BaseModel, frozen=True):
    name: str; column: str; edm_type: str; nullable: bool = True
    precision: int | None = None; scale: int | None = None; virtual: bool = False
class EntitySchema(BaseModel, frozen=True):
    entity_set: str; slug: str; properties: tuple[EdmProperty, ...]; key: tuple[str, ...]
    stable_order: tuple[str, ...]; partition_column: str | None; timezone: str = "UTC"
    revision: str; source: Literal["declared", "prepare"]
```

### Does NOT Exist
- ~~an existing XML/CSDL helper in QuerySource~~ — created here
- ~~Capabilities or Core vocabulary annotations~~ — not emitted in this phase
- ~~`NavigationProperty`~~ — out of scope

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/csdl.py",
      "action": "CREATE"
    },
    {
      "path": "tests/odata/test_csdl.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Namespaces: `edmx` = `http://docs.oasis-open.org/odata/ns/edmx`, default `http://docs.oasis-open.org/odata/ns/edm`.
- Key properties are emitted `Nullable="false"` regardless of the declared flag.
- `Edm.Decimal`: emit `Precision`/`Scale` when declared, else `Scale="variable"`; `Edm.DateTimeOffset`: `Precision="6"` unless declared.
- Sort entity types and sets by name so the output is deterministic.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Write `build_metadata` — *why*: Power Query rejects a feed without a valid `$metadata` and a key per entity type.
2. Write `build_service_document`.

### `querysource/odata/csdl.py` (CREATE)
```python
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
    # FILL IN: entity types (sorted by entity_set), facets per the Implementation Notes, then the
    # container — bounded by AC1 and test_metadata_xml.
    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def build_service_document(schemas: Sequence[EntitySchema], *, base_url: str) -> dict:
    """Return {"@odata.context": "<base>/$metadata", "value": [{"name", "kind": "EntitySet", "url"}]}."""
    return {
        "@odata.context": f"{base_url}/$metadata",
        "value": [
            {"name": s.entity_set, "kind": "EntitySet", "url": s.entity_set}
            for s in sorted(schemas, key=lambda item: item.entity_set)
        ],
    }
```
**Why**: Shapes are fixed by spec §3 Module 5 and the OData 4.0 CSDL. `base_url` is the configured public root, never the request host.

### FILL IN checklist
- [ ] `csdl.py::build_metadata` — types, facets, container
- [ ] `tests/odata/test_csdl.py`

---

## Acceptance Criteria

- [ ] The XML parses with `lxml` and has `Version="4.0"`.
- [ ] Every entity type has a `Key` whose properties are non-nullable.
- [ ] Decimal and DateTimeOffset facets follow the notes.
- [ ] The service document lists the sets sorted by name with relative urls.
- [ ] Zero schemas produce a valid empty container.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_csdl.py -q`

---

## Test Specification

```python
# tests/odata/test_csdl.py
from lxml import etree
from querysource.odata.csdl import EDM_NS, build_metadata, build_service_document
from querysource.odata.schema import EdmProperty, EntitySchema

def _schema(name="Sales"):
    props = (EdmProperty(name="sale_id", column="sale_id", edm_type="Edm.Int64", nullable=False),
             EdmProperty(name="amount", column="amount", edm_type="Edm.Decimal", precision=18, scale=4))
    return EntitySchema(entity_set=name, slug=name.lower(), properties=props, key=("sale_id",), revision="r1", source="declared")

def test_metadata_xml():
    root = etree.fromstring(build_metadata([_schema()], namespace="QuerySource"))
    ns = {"e": EDM_NS}
    assert root.xpath("//e:EntityType[@Name='SalesType']/e:Key/e:PropertyRef/@Name", namespaces=ns) == ["sale_id"]
    assert root.xpath("//e:EntitySet[@Name='Sales']/@EntityType", namespaces=ns) == ["QuerySource.SalesType"]

def test_service_document():
    doc = build_service_document([_schema("B"), _schema("A")], base_url="https://h.test/odata")
    assert [v["name"] for v in doc["value"]] == ["A", "B"]
```

---

## Agent Instructions

1. Work in the FEAT-188 feature worktree
   (`parrot sdd worktree ensure --slug querysource-powerbi --feature-id FEAT-188`), never on `dev`.
2. Read the spec section named in Context. Check every `Depends-on` task is `done` in
   `sdd/tasks/index/querysource-powerbi.json`.
3. Re-verify the Codebase Contract before writing code; if something moved, fix the contract first.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands.
5. Stage only the files this task lists. Close with
   `parrot sdd task close TASK-986 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-986
- Feature: querysource-powerbi
- Implementation SHA: dae77d8a582e01532df758c306e7ad0419213c22
- Closed at (UTC): 2026-12-29T14:29:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | 232 passed, only the 2 failures and 8 errors of issue:3b86ce370b7e |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 123s · Tokens: n/a |
