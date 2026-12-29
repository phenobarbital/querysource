---
id: FEAT-189
title: Scoped API keys for stored MultiQuery pipelines under strict ABAC
slug: apikeys-scoped-multiquery
type: feature
mode: enrichment
status: accepted
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-28
  summary_oneline: Allow API keys on stored MultiQuery, limited by per-key scopes and strict ABAC
overall_confidence: medium
base_branch: dev
projects: [querysource]
tags: [api-keys, multiquery, abac, scopes, security, power-bi]
research_state: sdd/state/FEAT-189/
created: 2026-12-28
updated: 2026-12-28
---

# FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-189/`](../state/FEAT-189/)

---

## 0. Origin

> Permitir API keys (X-API-KEY, navigator-auth APIKeyAuth) en MultiQuery guardadas (stored multi, /api/v3/queries/{slug} y /api/v1/service/queries/{slug} con provider multi), con control de permisos PBAC por cada consulta hija. Motivo: informes de Power BI que consumen slugs MultiQuery (p. ej. Roadshows_projected_exec) reciben 403 con API key y bloquean la migracion a API key; las consultas simples ya funcionan por /api/v1/service/queries/{slug}.

Refinement by the user during research:

> Aceptar API Keys debería tener restricciones, o sea, definir API keys con scopes y Politicas ABAC estrictas, un MultiQuery es un data pipeline peligroso si un API Key se filtra

**Initial signals**: additive verb ("permitir"); entities: API key, stored MultiQuery, PBAC; acceptance criteria provided: no.

---

## 1. Synthesis Summary

Power BI reports that read stored MultiQuery slugs get 403 with an API key, while single slugs work. The rejection is one deliberate gate, but removing it alone would be unsafe: a stored MultiQuery can write tables, export files and call external systems, and a key has the full reach of its owner. This proposal opens stored MultiQuery to keys only through explicit per-key grants. A keyed run needs the owner's permissions **and** a grant for that key on that pipeline **and** a grant for each risky capability the pipeline uses, all checked before anything runs. Per-key scopes start as ABAC policies in QuerySource and later move onto the key in navigator-auth.

**Prerequisite**: a separate fix, delivered first, for two gaps that already affect session users (§3).

---

## 2. Codebase Findings

> Grounded in `sdd/state/FEAT-189/findings/`. Paths under `.venv/` are the installed navigator-auth 1.1.0.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `querysource/handlers/tenant.py` | `TenantQueryHandler.service_query` | 277-304 | entrypoint and gate that rejects keyed stored multis | F001 |
| 2 | `querysource/handlers/tenant.py` | `TenantQueryHandler.query` | 325-330 | entrypoint and gate that rejects keyed stored multis | F001 |
| 3 | `querysource/handlers/tenant.py` | `TenantQueryHandler._prepare` | 200-202 | entrypoint and gate that rejects keyed stored multis | F001 |
| 4 | `querysource/handlers/multi.py` | `QueryHandler.query` | 411-413 | HTTP preflight blind to stored children | F002 |
| 5 | `querysource/handlers/multi.py` | `QueryHandler.query` | 467-493 | HTTP preflight blind to stored children | F002 |
| 6 | `querysource/handlers/multi.py` | `QueryHandler._preflight_multiquery` | 32-34 | HTTP preflight blind to stored children | F002 |
| 7 | `querysource/handlers/multi.py` | `QueryHandler.query` | 517-528 | identity not forwarded to MultiQS | F003 |
| 8 | `querysource/queries/multi/__init__.py` | `MultiQS.query` | 747 | identity not forwarded to MultiQS | F003 |
| 9 | `querysource/queries/obj.py` | `QueryObject.build_provider` | 145 | identity not forwarded to MultiQS | F003 |
| 10 | `querysource/queries/multi/__init__.py` | `MultiQS._preflight_principal` | 429-479 | library preflight that sees stored children | F004 |
| 11 | `querysource/queries/multi/__init__.py` | `WRITE_DESTINATIONS` | 93 | library preflight that sees stored children | F004 |
| 12 | `querysource/queries/multi/__init__.py` | `MultiQS.query` | 685-691 | merge of request conditions into children | F006 |
| 13 | `querysource/queries/multi/__init__.py` | `MultiQS.query` | 678-681 | merge of request conditions into children | F006 |
| 14 | `querysource/queries/multi/sources/executors.py` | `RemoteExecutor.execute` | 224 | merge of request conditions into children | F006 |
| 15 | `policies/baseline.yaml` | `authenticated_allow_all` | 21-42 | shipped policies | F007 |
| 16 | `policies/defaults.yaml` | `admin_full_access` | 7-42 | shipped policies | F007 |
| 17 | `.venv/lib/python3.11/site-packages/navigator_auth/abac/policies/resources.py` | `SubjectSpec` | 183-192 | per-key policy selectors (installed navigator-auth) | F008 |
| 18 | `.venv/lib/python3.11/site-packages/navigator_auth/abac/context.py` | `snapshot_request_credentials` | 217-230 | per-key policy selectors (installed navigator-auth) | F008 |
| 19 | `.venv/lib/python3.11/site-packages/navigator_auth/backends/api.py` | `APIKeyAuth.authorize` | 261 | per-key policy selectors (installed navigator-auth) | F008 |
| 20 | `querysource/auth/enforcement.py` | `enforce_principal` | 194 | request-less policy evaluation | F009 |
| 21 | `querysource/auth/enforcement.py` | `_ServiceRequest` | 48-67 | request-less policy evaluation | F009 |
| 22 | `querysource/interfaces/queries.py` | `AbstractQuery.__init__` | 127 | request-less policy evaluation | F009 |
| 23 | `tests/auth/test_service_apikey.py` | `test_key_cannot_dispatch_stored_multi` | 121-123 | tests, audit and docs that pin the boundary | F011 |
| 24 | `tests/auth/test_service_apikey.py` | `test_key_restrictions` | 103-105 | tests, audit and docs that pin the boundary | F011 |
| 25 | `policies/HARDENING.md` | `HARDENING` | 330 | tests, audit and docs that pin the boundary | F011 |
| 26 | `querysource/queries/query_log.py` | `query_middleware` | 108 | tests, audit and docs that pin the boundary | F011 |

### 2.2 Constraints Discovered

- **Key evidence is read only from the request.**
  *Implication*: Key decisions must be evaluated with the real request; a QSPrincipal alone would lift key-specific denies.
  *Evidence*: F009

- **MultiQS refuses request= together with principal=.**
  *Implication*: The keyed preflight needs an explicit seam instead of passing both.
  *Evidence*: F009

- **Single slugs keep inheriting the owner permissions.**
  *Implication*: The key default deny must use new actions, not slug:execute.
  *Evidence*: F007

- **baseline.yaml grants every action to any authenticated caller.**
  *Implication*: A missing deny policy would open the new actions; the code must detect that and refuse.
  *Evidence*: F007

- **A rotated key gets a new device_id.**
  *Implication*: Device-pinned grants must be updated on rotation until scopes live on the key.
  *Evidence*: F010

- **Unmarked handlers reject keys and executions are audited.**
  *Implication*: Keep the opt-in marker and the usage audit.
  *Evidence*: F011

### 2.3 Recent History (Relevant)

| Commit | When | Message |
|--------|------|---------|
| `62850062` | 2026-12-27 | feat(auth): scope navigator-auth 1.0 API keys to stored queries and audit HTTP usage |
| `57b2b0f1` | 2026-12-24 | fix(policies): grant query management to superuser instead of qs-team |
| `4537e623` | 2026-12-03 | fix(pbac-based-per-user-filter): resolve caller identity without the PBAC gate and answer 403 on denial |

*Evidence*: F012. Leaving MultiQuery out of key scope was a deliberate choice in `62850062`, documented in `policies/HARDENING.md` (F011).

---

## 3. Probable Scope

### Threat model

A key is a long-lived secret stored in reports and gateways. Assume it leaks. The holder must be able to run only the pipelines granted to that key, with only the capabilities granted for each, and must not be able to change what the pipeline does.

### Prerequisite fix (separate, first)

Brief `multiquery-preflight` (hotfix to `main`). It affects session callers today, so it is not part of this feature:

1. **Stored pipelines are not authorised over HTTP** (F002–F004). On v3 not even the parent slug is checked. The preflight must run on the loaded definition: child slugs, files, raw SQL, hooks and write steps.
2. **Request conditions can set `remote` and `worker`** on a child (F006), choosing the host that receives the query. For a plain slug they can also replace `slug` and `tenant`, or add files and sources. Only the stored definition may set them.

It should also decide whether `Table`, `DWHDestination`, `ToS3` and `ToSharepoint` outputs need a grant for sessions (F005). Fixing item 1 can deny users who run a pipeline today without permission on its children; review policies before deploying.

### What's New

- **Capability actions**, evaluated only for keyed requests, on the *parent slug* as resource. Names are provisional:

| Action | Needed when the stored pipeline… | The owner must also hold |
|---|---|---|
| `slug:multi_execute` | always | `slug:execute` on the parent and every child |
| `slug:multi_source` | has files or external sources | today's file check |
| `slug:multi_raw` | has a raw SQL child | `raw_query:execute` |
| `slug:multi_export` | sends data to S3, SharePoint or similar | — |
| `slug:multi_write` | writes or deletes in a database or DWH, or declares hooks | `datasource:use` on `pg_admin` where required today |
| `slug:multi_remote` | runs a child on a remote worker | — |

  Binding the grant to the parent slug means that a key allowed to write through one pipeline cannot write through another.
- **Shipped default deny** for these actions when `auth_methods: [apikey]`, above the priority of `admin_full_access`, so that a superuser's key gets nothing by default. Grants name the key by owner and device.
- **Fail-closed check**: keyed MultiQuery stays disabled when the loaded policies would allow these actions to a key with no grant. Without it, a deployment missing the deny file would be opened by `baseline.yaml`.
- **Phase 2, navigator-auth**: scopes stored on the key, shown at creation, copied on rotation and exposed as verified request evidence. QuerySource then requires the scope *and* the policy. Scopes only narrow access.

### What Changes

- **`querysource/handlers/tenant.py`::TenantQueryHandler.query** — replace the unconditional 403 with the keyed preflight. *Evidence*: F001
- **`querysource/handlers/multi.py`::QueryHandler.query** — forward verified identity, and accept from a keyed body only per-child filter conditions and output format options. *Evidence*: F002, F003
- **`querysource/queries/multi/__init__.py`::MultiQS** — classify the loaded definition by capability and run the complete preflight before starting any child. An unknown step or source type is denied. *Evidence*: F004, F005
- **`policies/`** and **`policies/HARDENING.md`** — default deny, commented grant example, rotation procedure. *Evidence*: F007, F011
- **`tests/auth/test_service_apikey.py`** — the stored-multi test changes from "always 403" to "denied without a grant". *Evidence*: F011

### What's Untouched (Non-Goals)

- v2 and v3 routes: keys stay rejected. Reports move to `/api/v1/service/queries/{slug}`.
- Inline MultiQuery, the query executor and other tenants' routes: still closed to keys.
- Single stored queries keep inheriting the owner's permissions, by user decision.
- Key rotation itself (navigator-auth FEAT-144).

### Patterns to Follow

- All-or-nothing preflight, as in `MultiQS._preflight_principal`. *Evidence*: F004
- Opt-in marker plus usage audit; add parent slug, capabilities used and key device to the audit entry, never the key. *Evidence*: F011
- Two decisions per check: owner-only through `enforce_principal`, and key-specific with the real request. Both must allow. *Evidence*: F009

### Integration Risks

- **Residual exposure**: a leaked key still reads every single slug its owner can read. Mitigation: issue report keys to a dedicated low-privilege user, never to a personal or superuser account. *Evidence*: F007
- **Capabilities behind transforms**: some transforms call external services (for example GoogleMaps). The spec must classify every transform. *Evidence*: F005
- **Per-user filters**: children currently receive no principal; filtered children may start to filter or deny once identity is forwarded. *Evidence*: F003
- **Rotation before Phase 2**: a rotated key loses its grants until the policy is updated; the grace period covers the change. *Evidence*: F010
- **Version floor**: `pyproject.toml` accepts navigator-auth 1.0.0; raise it to the first release with key selectors. *Evidence*: F008

### Acceptance signals for the spec

- A key without a grant runs no stored MultiQuery, even when its owner is superuser.
- With a grant, one denied child or capability means that nothing runs and nothing is written.
- A key-specific deny still applies to every child (guards C7).
- A keyed body cannot add `queries`, `files`, `sources`, `Output`, hooks, `remote` or `worker`.
- Single slugs behave with a key exactly as today.

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | Keyed requests to a stored multi are stopped by one gate in TenantQueryHandler.query | F001 | high | read directly; the 403 was also observed on a live instance |
| C2 | Stored children, files, raw SQL, hooks and writes are not authorised over HTTP for any caller | F002, F003, F004 | high | three independent reads agree; reproduced in-process |
| C3 | A request body can set remote and worker on a child that does not define them | F006 | high | reproduced in-process; reach depends on deployment network access |
| C4 | Table, DWH, S3 and SharePoint outputs need no extra grant | F004, F005 | high | WRITE_DESTINATIONS and the registry read directly |
| C5 | With the shipped policies a key reaches everything its owner reaches | F007 | high | policy files read; the production policy set was not inspected |
| C6 | ABAC can target one key by owner and device in navigator-auth 1.1.0 | F008 | high | selector and evidence code read |
| C7 | Evaluating a keyed request through QSPrincipal alone lifts key-specific denies | F009 | medium | inferred from both code paths; needs a regression test |
| C8 | Per-key scopes need new work in navigator-auth | F010 | high | explicit non-goal in FEAT-144 |
| C9 | New slug actions with a high-priority deny isolate MultiQuery from single slugs | F007, F008 | medium | consistent with documented priority rules; wildcard action matching was not tested |

Distribution: **7** high, **2** medium, **0** low.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **Where do per-key scopes live?** — *Resolved*: Ambos, por fases: ABAC policies per key in QuerySource first, then scopes stored on the key in navigator-auth
  *Resolves claims*: C6, C8
- [x] **Does the default deny also apply to single stored queries?** — *Resolved*: Solo a MultiQuery
  *Resolves claims*: C5, C9
- [x] **What may a keyed MultiQuery contain?** — *Resolved*: Todo con permiso explícito
  *Resolves claims*: C4
- [x] **How are the gaps that also affect sessions handled?** — *Resolved*: Arreglo aparte y antes
  *Resolves claims*: C2, C3

### Unresolved (defer to spec / implementation)

- [ ] **Is Phase 2 an amendment of navigator-auth FEAT-144 or a new feature there?** — *Owner*: Jesus Lara
  *Note*: FEAT-144 is approved with its tasks pending, and per-key scopes are one of its non-goals.
- [x] **Does the prerequisite fix go to `main` as a hotfix or to `dev`?** — *Resolved*: hotfix to `main`
- [ ] **Which capabilities does `Roadshows_projected_exec` use?** — *Owner*: tbd
  *Note*: its definition was not read; it decides the first grant.

---

## 6. Recommended Next Step

Release the `multiquery-preflight` hotfix, then **`/sdd-spec FEAT-189`** — *Rationale*: Scope and boundaries are fixed by four user decisions; two medium-confidence behaviours can be settled by tests in the first task.

### Alternatives

- **`/sdd-brainstorm FEAT-189`** — to compare other ways to model capabilities.
- **Stopgap** — run `Roadshows_projected_exec` with a session or bearer until this ships.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-189/state.json` |
| Source (raw) | `sdd/state/FEAT-189/source.md` |
| Research plan | `sdd/state/FEAT-189/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-189/findings/F001-*.md` … `F012-*.md` |
| Synthesis (JSON) | `sdd/state/FEAT-189/synthesis.json` |

**Budget** (approximate): 41 / 40 files, 30 / 25 greps, 3 / 10 git, 209 / 300 s. Truncated: **no**. The plan was recorded after execution, and the plan gate was merged into the synthesis review.

**Not verified**: claim C7 comes from reading code. C2 and C3 were reproduced in-process with fakes, not against a server. Production policies were not inspected.

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara / Claude Code |
