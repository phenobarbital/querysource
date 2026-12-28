---
id: F021
query_id: "Q035"
type: read
intent: "Tenant models (tenant/program/store)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-021]
---

# F021 — tenant_models.py: TenantQueryDefinition mirrors QueryModel minus program_slug; there is no tenant/program/client entity model

## Summary

`querysource/tenant_models.py` (90 lines) declares a single class, `TenantQueryDefinition(datamodel.BaseModel)`: every `QueryModel` field except `program_slug` ("tenant schema selection is structural (the physical store), never a model field"). There is no Tenant, Program, Client or Store ORM model in this file: a "tenant" in QS is a physical definitions table (a PostgreSQL schema) discovered at startup (`TenantRegistry`, FC-022), and a "program" is just the `program_slug` string on legacy rows plus the `programs` claim in the caller's userinfo.

## Citations

- path: `querysource/tenant_models.py`
  lines: 24-34
  symbol: `TenantQueryDefinition`
  excerpt: |
    class TenantQueryDefinition(BaseModel):
        """Persistence-validated tenant query definition.
    
        Declares every ``QueryModel`` field except ``program_slug`` — tenant
        schema selection is structural (the physical store), never a model
        field — with the exact defaults, validation and JSON/array metadata
        of the legacy model. ``datamodel.BaseModel`` rejects unexpected
        keyword arguments (``TypeError``) by construction, so passing
        ``program_slug`` here is rejected before model construction rather
        than silently ignored.
    # (excerpt = lines 24-33)

- path: `querysource/tenant_models.py`
  lines: 35-50
  symbol: `TenantQueryDefinition (fields)`
  excerpt: |
        conditions: Optional[dict] = Field(required=False, db_type='jsonb', default_factory=dict)
        cond_definition: Optional[dict] = Field(required=False, db_type='jsonb', default_factory=dict)
        fields: List[str] = Field(required=False, db_type='array', default_factory=list)
        filtering: Optional[dict] = Field(required=False, db_type='jsonb', default_factory=dict)
        ordering: List[str] = Field(required=False, db_type='array', default_factory=list)
        grouping: List[str] = Field(required=False, db_type='array', default_factory=list)
    # (excerpt = lines 45-50)

- path: `querysource/tenant_models.py`
  lines: 63-73
  symbol: `TenantQueryDefinition.user_filtering / user_filter_options`
  excerpt: |
        user_filtering: bool = Field(
            required=False,
            default=False,
            comment="Per-user automatic filtering compiled from user_filter_options (FEAT-184).",
        )
        user_filter_options: Optional[dict] = Field(
            required=False,
            db_type="jsonb",
            default_factory=dict,
            comment="Typed rule list: {rules, program, bypass} (FEAT-184).",
    # ... (excerpt = lines 63-72)

- path: `querysource/tenant_models.py`
  lines: 1-15
  symbol: `module docstring (datamodel typing constraint)`
  excerpt: |
    Note: this module intentionally does NOT use
    ``from __future__ import annotations`` (PEP 563), and uses
    ``typing.Optional``/``typing.List`` rather than ``X | None``/``list[X]``
    union syntax. This project's Cython ``datamodel`` validator resolves field
    types at runtime from the live type objects: with postponed evaluation the
    annotations become plain strings, and with ``X | None`` unions combined
    with a non-trivial type (e.g. ``dict | None``) construction fails with
    ``TypeError: Expected type, got types.UnionType``. Both failure modes were
    verified directly against the installed ``datamodel`` package in this
    worktree. ``querysource/models.py`` (``QueryModel``) follows the same
    # (excerpt = lines 4-13)

## Notes

- Convention to respect in any new datamodel model: no `from __future__ import annotations`, use `typing.Optional`/`List` (the Cython `datamodel` validator resolves types at runtime) — relevant if the OData schema declaration is added as a model field.
- The plan's intent mentions "tenant/program/store": store = `QueryStore` dataclass in `querysource/tenants.py`.
- No credential -> client mapping table exists on the QS side; it must come from navigator-auth claims (`programs`, `groups`) [cross-lane: type=codebase-navauth, intent=where userinfo.programs / groups are populated for Azure-authenticated users and for API keys].
