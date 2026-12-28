---
id: F001
query_id: "Q019"
type: grep
intent: "Prove absence/presence of any prior OData work."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-001]
---

# F001 — No prior OData / $metadata / CSDL work exists in QuerySource

## Summary

A word-bounded search (`\bodata`, `\$metadata`, `\bcsdl\b`, `edm.<type>`) over `querysource/`, `docs/`, `tests/`, `sdd/specs`, `sdd/proposals` returns ZERO matches (excluding this feature's own state dir). The plan's literal case-insensitive pattern `odata|\$metadata|csdl` does list ~40 files, but only as a substring false positive (e.g. `nodata` / `NoData` identifiers); none of them is OData-related. A wiki query "odata endpoint power bi" surfaces only `policies/authorized.yaml` and a navigator-auth doc on allowed hosts for PowerBI. The feature is greenfield: no serializer, no CSDL builder, no `$filter` parser, no `/odata` route.

## Citations

- path: `(grep) querysource/ docs/ tests/ sdd/specs sdd/proposals`
  lines: n/a
  symbol: `\bodata|\$metadata|\bcsdl\b|edm\.`
  excerpt: |
    (no matches)

- path: `querysource/handlers/abstract.py`
  lines: 89-89
  symbol: `AbstractHandler.NoData (substring false positive of the loose pattern)`
  excerpt: |
        def NoData(
    # (excerpt = lines 89-89)

## Notes

- wiki hit worth a look by the auth lane: `navauth::file:documentation/authorization-hosts.md` ("Authorization Backends — Allowed Hosts & IPs (PowerBI)") and `querysource::file:policies/authorized.yaml` [cross-lane: type=codebase-navauth, intent=read navigator-auth documentation/authorization-hosts.md: existing PowerBI host/IP allow-list authz backend used today by Web.Contents clients].
