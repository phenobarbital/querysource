---
id: FEAT-188
title: Read-only OData v4 endpoint in QuerySource for Power BI (Entra ID, API keys, OAuth2 gateway path)
slug: querysource-powerbi
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-28
  summary_oneline: "Endpoint OData v4 en QuerySource para Power BI con auth Entra ID + API key y gateway para clientes externos"
overall_confidence: medium
base_branch: dev
projects: [querysource, navigator-auth]
tags: [odata, powerbi, entra-id, api-keys, oauth2-gateway, qsurl-ir]
research_state: sdd/state/FEAT-188/
created: 2026-12-28
updated: 2026-12-28
---

# FEAT-188 — Read-only OData v4 endpoint in QuerySource for Power BI

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline` + `file: artifacts/querysource-odata-powerbi-brief.md`
> **Audit**: [`sdd/state/FEAT-188/`](../state/FEAT-188/)

---

## 0. Origin

The original request, preserved verbatim. The full source, including the attached brief, is at `sdd/state/FEAT-188/source.md`.

> querysource-powerbi -- Actualmente usuarios que requieren PowerBI acceden a query-slugs usando PowerQuery pero con las limitaciones de la imposibilidad de iniciar sesión Oauth2, Device Flow o BasicAuth reduciendo todo a api keys, la idea de este proposal es construir un Endpoint Odata v4 de PowerBI para exponer consultas con soporte Entra ID (usando para ello navigator-auth como base, con repositorio en ../navigator-auth y su integración actual a Azure), aunque el brief explica parte del funcionamiento @artifacts/querysource-odata-powerbi-brief.md necesitamos plantear la posibilidad de si podemos además definir un Gateway para accesos de clientes externos fuera de Microsoft Entra ID, sin dejar de soportar Entra ID y API Keys, la investigación debe ser exhaustiva para permitir el desarrollo end-to-end de un Endpoint Odata v4 para Querysource.

**Initial signals** (extracted, not interpreted):
- Verbs: "construir", "exponer", "soporte", "definir un Gateway" → additive, feature-shaped
- Named entities: OData v4, Power BI / Power Query, Entra ID, navigator-auth (Azure integration), API keys, query slugs, Gateway
- Components / labels: none (inline source); the brief lists 8 codebase tasks (§5) and 15 research questions (§6)
- Acceptance criteria provided: yes, 1 (brief §7: scheduled refresh without gateway with both credentials, and visible folding of `$select` + `$filter`)

---

## 1. Synthesis Summary

QuerySource can expose saved queries to Power BI's native OData Feed connector as a third front-end over the existing qsurl IR: `QSUrlService.query` already runs URL → IR → `split` → `QS(residual=…)`, and the IR filter is a boolean tree whose operators cover the OData subset in the brief. The protocol surface is entirely new (service document, CSDL `$metadata`, OData JSON, `@odata.nextLink`), and three gaps in the engine shape the work: no stored column types or keys per slug, no result paging or row cap, and a flat pushdown in `_split_filter` that sends date ranges to memory. On authentication, the brief needs correcting: `AzureAuth.verify_external_token` rejects a token whose audience is the QuerySource API, nothing emits the `WWW-Authenticate: Bearer authorization_uri=…` challenge, API keys only arrive as `X-API-KEY` on one route, and Power BI's "Web API" credential does not deliver scheduled refresh, so keys should travel as the Basic password. For customers outside Entra the user chose a gateway path against the navigator-auth OAuth2 server (`Oauth2Provider._dispatch_grant`), which with Power BI means a custom connector plus an on-premises data gateway installed by the customer. The recommendation is `/sdd-spec`, preceded by a one-day spike on three Power BI behaviours the documentation does not settle.

---

## 2. Codebase Findings

> All entries in this section are grounded in the research findings persisted
> at `sdd/state/FEAT-188/findings/`. Each cites the finding ID(s) that justify
> its inclusion. Paths starting with `../navigator-auth/` are in the sibling
> checkout (branch `dev`, version 1.1.0 at research time). Findings F082–F102
> are external documentation and cite URLs.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `querysource/services.py` | `QuerySource.setup (slug routes)` | 179-201 | imperative route registration; new /odata routes are added here (before the catch-all tenant routes) | F002, F039 |
| 2 | `querysource/queries/query_log.py` | `query_middleware` | 90-99 | usage/audit + API-key gate for execution handlers; an OData handler must be listed in its map or it is neither audited nor key-guarded | F039, F072 |
| 3 | `querysource/handlers/qsurl.py` | `QSUrlService.query` | 44-53 | precedent to mirror: URL front-end -> IR -> split -> QS(residual) -> DataOutput, with PBAC slug:execute before the capability probe | F004, F068 |
| 4 | `querysource/qsurl/translate.py` | `split` | 136-303 | the single seam the OData compiler targets: IR dict + provider capabilities -> pushdown conditions + ResidualPlan | F068, F005 |
| 5 | `querysource/qsurl/translate.py` | `_split_filter` | 76-103 | pushdown is flat: only direct leaves of a root AND, one per column; everything else is residual | F005, F016 |
| 6 | `querysource/qsurl/_fallback.py` | `_lower_expr` | 299-329 | reference lowering of the IR filter tree ({and|or|not} + leaves {column, expression, value?, dtype?}) the OData parser must emit | F035, F014, F015 |
| 7 | `querysource/qsurl/residual.py` | `_leaf_mask` | 101-144 | in-memory evaluation of the full boolean tree and of every leaf operator OData $filter needs | F007 |
| 8 | `querysource/queries/qs.py` | `QS._apply_residual` | 131-154 | residual stage inside QS, guarded by QSURL_MAX_RESIDUAL_ROWS; cache stores the pushdown result | F036, F027 |
| 9 | `querysource/providers/abstract.py` | `BaseProvider.capabilities / residual_scan` | 42-45 | per-driver capability declaration that decides pushdown vs residual (mysql/sqlserver lack sort/limit/offset) | F034, F006 |
| 10 | `querysource/outputs/output.py` | `WRITERS` | 78-101 | lazy format -> writer registry; the OData JSON serializer is one entry + one writer module | F008, F069, F017 |
| 11 | `querysource/outputs/writers/json.py` | `jsonWriter` | 7-11 | minimal writer to model the OData writer on | F017 |
| 12 | `querysource/handlers/describe.py` | `QueryDescribe.columns` | 299-359 | only per-slug schema source (prepare, never execute); input for $metadata | F070, F009, F032 |
| 13 | `querysource/providers/pg.py` | `pgProvider.describe_columns` | 64-89 | typed columns (PostgreSQL type names) from a prepared statement; other providers return names only | F038, F020, F030 |
| 14 | `querysource/auth/slug_visibility.py` | `resolve_principal` | 100-168 | classifies the caller (SUPERUSER/PROGRAMS/AUTHZ/NO_PROGRAMS/NONE); basis for the service document listing | F011, F073 |
| 15 | `querysource/auth/slug_visibility.py` | `build_program_predicate` | 184-210 | SQL pre-filter of slugs visible to a principal (service document / $metadata scope) | F073, F071 |
| 16 | `querysource/auth/request_gate.py` | `enforce_request_pbac` | 65-74 | single PBAC decision per request; deny and no-session are 404, never 401 | F012, F018, F028 |
| 17 | `querysource/auth/principal.py` | `QSPrincipal` | 20-40 | session-less identity that a Bearer/Basic authenticated OData request can be mapped to | F010, F028 |
| 18 | `querysource/auth/user_filter.py` | `UserFilterRule` | 53-60 | server-side row predicates from identity attributes (user_filtering); the mechanism for "never trust the inbound $filter" | F023 |
| 19 | `querysource/handlers/tenant.py` | `TenantQueryHandler.service_query (bare 401/403)` | 283-292 | the only route that accepts API keys today (@allow_apikeys, X-API-KEY header, default store, single queries) | F013, F039, F072 |
| 20 | `../navigator-auth/navigator_auth/backends/azure.py` | `AzureAuth.verify_external_token` | 595-635 | existing Entra verifier: accepts only id_tokens for the login client or Graph-audience access tokens; rejects a token whose aud is the QuerySource API | F075, F040 |
| 21 | `../navigator-auth/navigator_auth/backends/external.py` | `ExternalAuth._verify_jwt` | 1500-1565 | reusable JWKS/aud/iss verifier (private) on which an Entra resource-server check can be built | F077, F041 |
| 22 | `../navigator-auth/navigator_auth/backends/jwksutils.py` | `get_jwks` | 94-95 | JWKS fetch with blocking requests and an lru_cache without TTL or refetch on unknown kid | F042 |
| 23 | `../navigator-auth/navigator_auth/auth.py` | `AuthHandler.bearer_challenge` | 1899-1906 | only WWW-Authenticate emitter (RFC 9728 resource_metadata); a 401 that already carries the header is preserved, which is the hook for the Power BI challenge | F048, F059 |
| 24 | `../navigator-auth/navigator_auth/backends/api.py` | `APIKeyAuth.get_payload` | 92-97 | API-key extraction: X-API-KEY header or ?apikey= only; Authorization: Basic is not read | F046, F047, F045 |
| 25 | `../navigator-auth/navigator_auth/decorators.py` | `allow_apikeys` | 667-672 | per-route opt-in for API keys (deny by default) | F061, F080 |
| 26 | `../navigator-auth/navigator_auth/middlewares/strategies.py` | `TokenStrategy.query_params` | 29-29 | plug-in contract of the unified middleware (extract/validate/should_enforce) | F043, F044, F076 |
| 27 | `../navigator-auth/navigator_auth/conf.py` | `AZURE_ADFS_TENANT_ID` | 450-450 | Azure settings: no audience / App ID URI / tenant allow-list setting exists | F049 |
| 28 | `../navigator-auth/navigator_auth/backends/oauth2/backend.py` | `Oauth2Provider._dispatch_grant` | 2704-2711 | navigator-auth as OAuth2 AS (auth code + PKCE, client credentials, refresh, device): token issuer for a custom-connector gateway path | F060, F078, F053, F055 |
| 29 | `../navigator-auth/navigator_auth/backends/oauth2/metadata.py` | `build_protected_resource_metadata` | 158-185 | RFC 9728 builder importable by a resource server | F079, F052 |
| 30 | `pyproject.toml` | `package-data for querysource.qsurl` | 232 | dependency pins and package-data entry a new .lark grammar needs | F037, F015 |

### 2.2 Constraints Discovered

- Power Query always requests $metadata and needs a service document; the OData 4.0 minimal conformance level also requires JSON, the OData-Version header, server-driven paging and 501 for unsupported options.
  *Implication*: CSDL XML generation is mandatory, not optional; answer as OData-Version 4.0 with @odata.-prefixed control information.
  *Evidence*: F082, F091

- The CSDL requires a Key on every entity type exposed by an entity set, and no stored slug declares a key or typed output columns.
  *Implication*: $metadata needs a schema resolver (describe_columns on PostgreSQL, a declared or inferred fallback elsewhere, cached) plus a synthetic non-null unique key column.
  *Evidence*: F087, F020, F070, F038

- Pushdown is flat: one condition per column under a root AND; a second condition on the same column, OR/NOT subtrees and unsupported operators go to the in-memory residual, and limit/offset are pushed only when the whole filter was pushed.
  *Implication*: A date range (ge X and lt Y) on one column is evaluated in memory and defeats $top/$skip pushdown; incremental refresh and paging need range pushdown added to the translator or they hit the residual row cap.
  *Evidence*: F005, F068, F016

- Slug execution has no row cap and no result paging; the only guards are QSURL_MAX_RESIDUAL_ROWS (50000) and residual_scan=False on Cassandra.
  *Implication*: @odata.nextLink paging and a cost policy for non-foldable filters are new work; the next link must carry the original query options.
  *Evidence*: F027, F036, F074, F029

- mysql and sqlserver providers declare no sort/limit/offset pushdown; no provider declares or/not/regex/distinct, and there is no count capability.
  *Implication*: Stable paging by $skip is only cheap on sql/pg/bigquery providers; $count needs a decision (inline count from the materialised result, or unsupported).
  *Evidence*: F034, F006

- DataOutput answers an empty result with 204, hard-codes Content-Type, uses a non-OData error envelope, and AbstractHandler.format matches Accept exactly.
  *Implication*: The OData handler must build its own responses (200 with an empty value array, application/json;odata.metadata=minimal, {"error":{code,message}}) instead of going through the stock negotiation.
  *Evidence*: F008, F018, F069, F091

- QuerySource handlers only authorise: a PBAC deny or a missing session is 404 and nothing emits WWW-Authenticate; navigator-auth emits only Bearer resource_metadata and Basic realm="oauth2".
  *Implication*: The 401 + WWW-Authenticate: Bearer authorization_uri=... challenge Power BI needs is new; it can be raised by the OData layer because an existing header on a 401 is preserved.
  *Evidence*: F012, F013, F048, F044, F059

- AzureAuth.verify_external_token rejects a token whose audience is the QuerySource API; there is no audience / App ID URI setting, no tenant allow-list and no tid-to-customer mapping; JWKS are fetched with blocking requests and cached without TTL.
  *Implication*: An Entra resource-server verifier is new code (built on ExternalAuth._verify_jwt): aud, iss by token version, tid allow-list, scp=user_impersonation, appid/azp, async JWKS with rotation handling.
  *Evidence*: F075, F040, F049, F042, F077, F102

- Power Query asks for a token whose resource is the service base URL, so the Application ID URI must equal that URL (verified domain), with scope user_impersonation and the Power Query / Power BI first-party client IDs pre-authorised.
  *Implication*: A dedicated resource app registration and a stable public host are prerequisites; the OData base URL cannot change afterwards without re-registering.
  *Evidence*: F095, F096, F097

- API keys are accepted only as the X-API-KEY header (QuerySource rejects ?apikey= with 403) on handlers marked __allow_apikeys__, today only /api/v1/service/queries/{slug}; keys are user-bound, unscoped, expire in 90-730 days and never create a session.
  *Implication*: Power BI cannot send X-API-KEY without hand-written M; the OData route needs a new transport (key as the Basic password) and an explicit opt-in, inside the FEAT-138 rules.
  *Evidence*: F039, F046, F061, F072, F080, F056

- For the native OData.Feed connector the documented Web API key transport is a URL query parameter named by ApiKeyName (hand-written M), and Web API credentials are reported as unsupported in the Power BI Service; Basic is listed as "requires gateway" on the connector page but refreshes without one per the Fabric connector page and community reports.
  *Implication*: The brief's "Web API" option does not deliver scheduled refresh; API keys should travel as the Basic password, and whether Basic refreshes gateway-less in the Service is the first thing the spike must prove.
  *Evidence*: F094, F093, F083

- A custom connector (generic OAuth2, Key or username/password) always needs a customer-installed on-premises data gateway to refresh in the Service; gateways belong to one tenant, so a provider-operated gateway cannot serve models in a customer tenant; the Power BI Service itself requires a work or school account.
  *Implication*: A "Gateway" for non-Entra customers can only be (a) Basic + API key with no gateway, (b) a custom connector against the navigator-auth OAuth2 server plus a gateway the customer installs, or (c) content hosted in the provider tenant; there is no gateway the provider can run for them.
  *Evidence*: F100, F101, F098

- There is no client entity: visibility is keyed on the programs claim, tenant stores and PBAC, and server-side row filters exist as user_filtering for SQL providers only.
  *Implication*: Every OData credential (Entra tid/oid or API key) must resolve to a navigator identity carrying programs/groups; the service document is the PBAC-filtered slug list for that identity.
  *Evidence*: F011, F071, F021, F022, F023, F073

- A new execution handler must be registered in QuerySource.setup before the tenant catch-all routes and listed in the query_middleware map; excluding /odata from navigator-auth would also disable API-key authorization and audit.
  *Implication*: Route order and middleware membership are part of the acceptance criteria.
  *Evidence*: F002, F039, F048

- Folding emits $select, $filter, $top, $skip (documented); multi-value filters arrive as an or-chain of eq, group-by/count is not folded, and the behaviour after a 400/501 is contradictory across reports.
  *Implication*: The server must accept every expression it can parse and evaluate the non-pushable part in memory rather than rejecting it; or-chains of eq on one column should be rewritten to an IN leaf.
  *Evidence*: F084, F085

- OData 4 has no zone-less timestamp; Edm.DateTimeOffset values without offset and decimals in exponent form break refresh, and incremental refresh needs the filtered column to be Date/Time.
  *Implication*: A fixed Postgres/pandas -> Edm map with normalised serialisation is required, and the typing of date columns for incremental refresh must be tested in the spike.
  *Evidence*: F088, F090

- Slugs with unresolved placeholders skip column preparation, and function imports with parameters do not appear in the Power BI navigator.
  *Implication*: Parameterised slugs need server-side defaults (or exposure of parameters as filterable columns) to stay in the no-M flow; otherwise they are out of the first phase.
  *Evidence*: F009, F089, F019

- The qsurl package needs lark and ships its grammar as package data; odata-query depends on the archived SLY and has no $select/$count; no maintained CSDL generator exists; lxml is already a dependency.
  *Implication*: Write a small Lark grammar for $filter/$orderby/$select and generate CSDL with lxml; add the grammar to package-data.
  *Evidence*: F092, F037, F015

- The navigator-auth OAuth2 server and middleware strategies changed heavily in the last days of December 2026, while the qsurl IR has been quiet since October.
  *Implication*: Build on the IR with confidence; pin and coordinate any navigator-auth change with its current release line.
  *Evidence*: F067, F066, F064, F065

### 2.3 Recent History (Relevant)

Representative commits per path (three newest per query; full lists in the findings).

| Finding | Path | Commit | Entry |
|---------|------|--------|-------|
| F062 | `querysource/auth/` | 62850062 | 62850062 2026-12-27 Jesus Lara — feat(auth): scope navigator-auth 1.0 API keys to stored queries and audit HTTP usage files touched: 47 files, +768/-360: app.py, pyprojec |
| F062 | `querysource/auth/` | 653946da | 653946da 2026-12-24 Jesus Lara — fix(fix-permissions-datasource): TASK-961 review fixes — read userinfo from non-dict S... |
| F062 | `querysource/auth/` | 4a1b09f9 | 4a1b09f9 2026-12-24 Jesus Lara — feat(fix-permissions-datasource): TASK-961 — engine-committed coder deliverable |
| F063 | `querysource/handlers/` | 62850062 | 62850062 2026-12-27 Jesus Lara — feat(auth): scope navigator-auth 1.0 API keys to stored queries and audit HTTP usage files touched: querysource/handlers/service.py (19), |
| F063 | `querysource/handlers/` | 53c9f13f | 53c9f13f 2026-12-24 Jesus Lara — Merge origin/dev into feat-FEAT-186-log-queries-run |
| F063 | `querysource/handlers/` | 4435b787 | 4435b787 2026-12-24 Jesus Lara — feat(fix-permissions-datasource): TASK-967 — bind parameters in VariablesService SQL |
| F064 | `querysource/qsurl/` | 9cbb4126 | 9cbb4126 2026-10-08 Jesus Lara — fix(qsurl): TASK-858 — evaluate residual regex leaves on RE2 only (issue:2241b8e60919) |
| F064 | `querysource/qsurl/` | 4a006741 | 4a006741 2026-10-07 Jesus Lara — Merge origin/dev into feat-FEAT-180-filter-with-partial-matching |
| F064 | `querysource/qsurl/` | e698954d | e698954d 2026-10-07 Jesus Lara — style(filter-with-partial-matching): TASK-853 — engine lint autofix |
| F065 | `../navigator-auth/navigator_auth/backends/azure.py` | a0be4f0 | a0be4f0 2026-12-27 Jesus Lara — fix(login): redirect backends never take a password at /api/v1/login |
| F065 | `../navigator-auth/navigator_auth/backends/azure.py` | cb9cd82 | cb9cd82 2026-12-27 Jesus Lara — fix: remove debug prints leaking session and user data to stdout |
| F065 | `../navigator-auth/navigator_auth/backends/azure.py` | 1c0516b | 1c0516b 2026-12-24 Jesus Lara — fix(identities): bind every identity link to the browser that started it |
| F066 | `../navigator-auth/navigator_auth/middlewares/` | facddb1 | facddb1 2026-12-26 Jesus Lara — fix(troctoken): keep the ?auth= query transport and redirect_uri |
| F066 | `../navigator-auth/navigator_auth/middlewares/` | 469c38e | 469c38e 2026-12-26 Jesus Lara — fix(troctoken-v2): TASK-314 review fixes — resolver denial is 401, not 503 |
| F066 | `../navigator-auth/navigator_auth/middlewares/` | 708a14f | 708a14f 2026-12-26 Jesus Lara — style(troctoken-v2): TASK-314 — engine lint autofix |
| F067 | `../navigator-auth/navigator_auth/backends/oauth2/` | b778500 | b778500 2026-12-27 Jesus Lara — fix(security): resolve GitHub CodeQL code-scanning alerts |
| F067 | `../navigator-auth/navigator_auth/backends/oauth2/` | e237664 | e237664 2026-12-27 phenobarbital — Merge pull request #721 from phenobarbital/feat-FEAT-142-oauth2-outbound-identity |
| F067 | `../navigator-auth/navigator_auth/backends/oauth2/` | 289b2dc | 289b2dc 2026-12-27 Jesus Lara — fix(login-bruteforce-device-cookie-challenge): count login attempts in flight and keep ... |

- `querysource/qsurl/` has 12 commits in total, all between 2026-09-24 and 2026-10-08: the IR is young but stable. *Evidence*: F064
- `verify_external_token` dates from 2026-09-04 (TASK-048 / TASK-049) and has not changed since; later Azure commits harden the interactive login only. *Evidence*: F065
- The navigator-auth OAuth2 server is the highest-churn area: the 20-commit cap covers only 2026-12-26 to 2026-12-27. *Evidence*: F067
- Commit `62850062` (API-key scoping) landed mainly in `querysource/services.py`, `querysource/handlers/tenant.py` and `querysource/queries/query_log.py`. *Evidence*: F062, F063

---

## 3. Probable Scope

### What's New

- **querysource/odata/ package** — OData v4 front-end: Lark grammar + compiler for $filter/$orderby/$select/$top/$skip/$count into the existing qsurl IR dict; Edm type map; CSDL (XML) builder; service-document and JSON payload serialisers; nextLink codec; OData error envelope
- **querysource/handlers/odata.py** — ODataService handler: GET /odata/ (service document), GET /odata/$metadata, GET /odata/{EntitySet} and /odata/{EntitySet}/$count, with its own response construction (no 204, OData headers)
- **Per-slug schema resolver + cache** — columns/types for $metadata from describe_columns (PostgreSQL, semantic), a declared-columns fallback, and a synthetic key column
- **OData credential layer** — resolves Authorization: Bearer (Entra access token for the QuerySource resource app) and Authorization: Basic (API key as password) to a navigator identity; emits 401 + WWW-Authenticate: Bearer authorization_uri=... when no credential is presented
- **Entra resource-server verifier (navigator-auth)** — public verifier on top of ExternalAuth._verify_jwt: audience = App ID URI / client id, issuer by token version, tenant allow-list, scp and appid/azp checks, async JWKS cache with rotation; plus the settings it needs
- **oid/UPN -> navigator user mapping** — per U4: an Entra caller resolves to an existing navigator user that has an Azure identity; unknown users are refused
- **Result paging** — server-driven paging with an opaque @odata.nextLink and a configurable page size
- **Gateway path: custom connector (.mez) against the navigator-auth OAuth2 server** — in scope per U1: OAuth sign-in (authorization code + PKCE, refresh) for customers without Entra, through a Power Query custom connector; Service refresh needs an on-premises data gateway installed in the customer tenant
- **Tests** — tests/odata/ (parser corpus, compiler, CSDL, serialiser) and handler/auth tests mirroring tests/handlers/test_qsurl_service.py and tests/auth/test_service_apikey.py

### What Changes

- **`querysource/services.py`::`QuerySource.setup`** — register the /odata route family before the tenant catch-all routes and add the handler to the query_middleware map  *Evidence*: F002, F039
- **`querysource/qsurl/translate.py`::`_split_filter`** — allow a bounded range (two comparisons on the same column) and or-chains of eq to be pushed down, so date windows and $top/$skip fold  *Evidence*: F005, F068
- **`querysource/outputs/output.py`::`WRITERS`** — add the odata writer entry (or bypass DataOutput for OData responses, since empty results must be 200)  *Evidence*: F008, F069
- **`querysource/handlers/qsurl.py`::`QSUrlService.query`** — factor the shared PBAC gate / capability probe / output-args steps so the OData handler does not become a third verbatim copy  *Evidence*: F004
- **`querysource/queries/query_log.py`::`query_middleware`** — recognise the OData handler and its Basic-transported API key in the API-key gate and audit record  *Evidence*: F039
- **`../navigator-auth/navigator_auth/backends/api.py`::`APIKeyAuth.get_payload`** — accept an API key sent as the password of Authorization: Basic on routes that opt in (or perform that translation in QuerySource before the middleware)  *Evidence*: F046, F080
- **`../navigator-auth/navigator_auth/backends/jwksutils.py`::`get_jwks`** — non-blocking fetch, TTL and refetch on unknown kid  *Evidence*: F042, F102
- **`../navigator-auth/navigator_auth/conf.py`::`AZURE_ADFS_TENANT_ID`** — new settings next to the Azure ones: resource audience / App ID URI, allowed tenants, required scope, accepted client app ids  *Evidence*: F049
- **`pyproject.toml`::`package-data for querysource.qsurl`** — package-data entry for the OData grammar  *Evidence*: F037

### What's Untouched (Non-Goals)

- Existing routes /api/v2/services/queries/{slug}, /api/v1/services/qsurl/{path}, /api/v1/service/queries/{slug} and their contracts
- The qsurl grammar, the Rust parser and the IR contract (OData only produces the same IR)
- Write operations (POST/PATCH/DELETE on entities), $batch, $expand/navigation, $apply, DirectQuery
- Multi-query (MultiQS) slugs and non-default tenant stores in the first phase
- Microsoft connector certification
- The interactive Azure login flow and TokenExchangeAuth

### Patterns to Follow

- URL front-end compiles to the IR and reuses translate.split + QS(residual=...)  *Evidence*: F004, F068, F036
- PBAC slug:execute is enforced before the capability probe; deny is indistinguishable from not found  *Evidence*: F004, F012
- Visible-slug listing through resolve_principal + build_program_predicate + filter_visible  *Evidence*: F011, F073
- Per-route API-key opt-in with @allow_apikeys and a pre-seeded request user_session, never a login  *Evidence*: F013, F061, F080
- Lark grammar shipped as package data with a parity/corpus test suite  *Evidence*: F015, F033, F037
- Typed columns via prepare-never-execute with a timeout  *Evidence*: F070, F038

### Integration Risks

- **Basic + API key may not refresh in the Power BI Service without a gateway**: the non-Entra story collapses to Desktop-only or to a customer-installed gateway; verify first in the spike  *Evidence*: F093, F094, F100
- **Organizational account against a third-party resource: Service refresh, multi-tenant (/common) and B2B guests are outside documented support**: Entra may work only for the provider tenant, or per customer tenant after admin consent; verify in the spike with the Service client id  *Evidence*: F095, F097, F098, F099
- **Date-range filters and paging fall to the in-memory residual**: full scans, 50000-row cap errors, slow or failing incremental refresh until range pushdown exists  *Evidence*: F005, F027, F090
- **$metadata quality for non-PostgreSQL or parameterised slugs**: untyped or missing columns; needs declared schemas or an inference pass with cache invalidation  *Evidence*: F009, F038, F089
- **Power Query behaviour after a 400/501 and with Capabilities annotations is not documented**: do not rely on rejection for fallback; accept and evaluate in memory under a cost guard  *Evidence*: F084, F085
- **navigator-auth OAuth2 and middleware code is in heavy flux**: changes there need coordination with the 1.x release line and its own tests  *Evidence*: F067, F066
- **Unwrapped JWKS cache and blocking HTTP in the event loop**: key rotation breaks validation until restart; a slow Microsoft endpoint blocks the worker  *Evidence*: F042
- **App ID URI must equal the public base URL on a verified domain**: the host name is a contract; staging and production need separate registrations  *Evidence*: F095, F097

### Protocol surface (first phase)

| Request | Response | Notes | Evidence |
|---------|----------|-------|----------|
| `GET /odata/` | service document: one entity set per slug visible to the credential | visibility through `resolve_principal` + `build_program_predicate` + PBAC | F082, F011, F073 |
| `GET /odata/$metadata` | CSDL XML, one entity type per visible slug, synthetic key | always requested by Power Query; types from `describe_columns` (PostgreSQL), BigQuery schema or declared columns | F082, F087, F088, F038, F030 |
| `GET /odata/{EntitySet}` | `{"@odata.context", "value": [...], "@odata.nextLink"?}`, HTTP 200 even when empty | `$select`, `$filter`, `$orderby`, `$top`, `$skip`, `$count=true` compiled to the IR | F084, F086, F091, F008 |
| any unauthenticated request | 401 + `WWW-Authenticate: Bearer authorization_uri=…` | Power Query sends an empty bearer first | F095, F048 |
| errors | `{"error": {"code", "message"}}` with `OData-Version: 4.0` | never rely on 400/501 to trigger client fallback | F091, F084 |

### Authentication matrix

| Power BI credential | Transport reaching QuerySource | Gateway needed for Service refresh | Server work | Status | Evidence |
|---|---|---|---|---|---|
| Organizational account (same tenant) | `Authorization: Bearer <Entra access token>`, aud = App ID URI = base URL | no (documented handshake) | 401 challenge, resource app registration, new verifier on `ExternalAuth._verify_jwt`, oid/UPN → navigator user (U4) | medium confidence; confirm in spike | F095, F096, F099, F075, F077, F102 |
| Organizational account (other tenants, guests) | same | unknown | tenant allow-list, admin consent per tenant | outside documented support | F097, F098 |
| Basic, API key as password | `Authorization: Basic base64(:key)` | documentation contradictory | accept Basic-transported key on opted-in OData routes | **low confidence; first spike item** | F093, F094, F046, F061 |
| Web API (key) | URL parameter named by `ApiKeyName` (hand-written M) | n/a: reported unsupported in the Service | none; not recommended | documented transport, not usable for refresh | F094, F083 |
| Custom connector, OAuth against navigator-auth (U1) | bearer issued by the navigator-auth OAuth2 server | **yes, installed by the customer**; a provider-run gateway cannot serve a customer tenant | `.mez` connector, OAuth client registration, bearer validation of navigator-auth tokens on the OData routes | server side exists; connector untested | F100, F101, F060, F078 |

### Spike before freezing the auth tasks (1 day)

1. Basic with an API key as password: publish and schedule a refresh in the Power BI Service with no gateway. Capture the headers. *Resolves*: C12
2. Organizational account: Desktop sign-in, then scheduled refresh in the Service (client `b52893c8-…`), same tenant first, then a second tenant. *Resolves*: C13, C14
3. A `RangeStart`/`RangeEnd` filter on a date column: read the folded URL in the server log with each date typing option. *Resolves*: C20
4. Minimal custom connector doing authorization code + PKCE against the navigator-auth OAuth2 server through a gateway. *Resolves*: C16

### Incremental refresh: recommended date typing (to confirm in spike item 3)

Follow-up after the review (2026-12-28). Recommendation, in order of preference:

1. **Companion `Edm.Date` column as the partition column (default).** For a slug that declares a partition column (for example `created_at`), `$metadata` also exposes a virtual `created_at_date` of type `Edm.Date`. The user filters it with `Date.From(RangeStart)` / `Date.From(RangeEnd)`. This is the only comparison shape Microsoft documents as folding over an OData feed (`$filter=postingDate gt 2022-08-17`). The server rewrites `created_at_date ge D1 and created_at_date lt D2` into a half-open range on the real column, which is why range pushdown in `_split_filter` is in scope. Day granularity only; day boundaries in UTC unless the slug declares a time zone. *Evidence*: F090, F005
2. **Also accept `Edm.DateTimeOffset` literals on the original column**, so `DateTime.AddZone(RangeStart, 0)` works if it folds. It costs nothing on the server (the same range pushdown) but its folding is unverified. *Evidence*: F090, F088
3. **Do not build the integer `yyyymmdd` key** unless both options above fail to fold; it is documented for SQL sources only. *Evidence*: F090

Serialisation rules that go with it: timestamps without zone are emitted as UTC with an explicit `Z`, never without offset, and decimals never in exponent form (both break refresh). *Evidence*: F088

Judge folding from the requests issued by Apply/refresh in the server log, not from the editor preview, which does not fold. *Evidence*: F090

User positions on the spike items (2026-12-28): item 1, expected to work without a gateway (still to be confirmed by the spike); item 2, to be verified; item 4, confirmed as in scope.

Prerequisite outside the codebase: a verified domain and a resource app registration whose Application ID URI equals the OData base URL, with scope `user_impersonation` and the Power Query client IDs pre-authorised (F095, F097).

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | QuerySource has no prior OData code; the feature is greenfield. | F001 | high | Word-bounded search returned zero matches. |
| C2 | QSUrlService is a working precedent for a URL front-end that compiles to the IR and reuses split, QS(residual) and DataOutput. | F004, F068, F036 | high | Handler, translator and QS residual path read directly. |
| C3 | The IR filter is a boolean tree and every OData operator in the brief has a one-to-one IR expression; the in-memory stage evaluates the whole tree. | F035, F015, F007 | high | Lowering code, grammar and residual evaluator read directly. |
| C4 | Pushdown is flat (one condition per column under a root AND), so a date range on one column is evaluated in memory and blocks limit/offset pushdown. | F005, F068, F016 | high | translate.split read directly and stated in the public doc. |
| C5 | No per-slug typed output schema or key is stored; typed columns are available only through describe_columns on PostgreSQL (and the semantic provider). | F020, F038, F070, F009 | high | Model, provider overrides and describe handler read directly. |
| C6 | Slug execution has no row cap or result paging. | F027, F074, F029 | high | Limits inventory by grep plus reading of the pagination helper. |
| C7 | The existing Azure backend cannot validate a Power BI token whose audience is the QuerySource API; a new verifier built on _verify_jwt is required. | F075, F040, F077, F049 | high | verify_external_token, its helpers and the settings read directly. |
| C8 | Nothing in either repository emits WWW-Authenticate: Bearer authorization_uri; a 401 that already carries the header is preserved by navigator-auth. | F013, F048 | high | Grep in both repositories plus reading of auth_middleware. |
| C9 | API keys cannot reach an OData route today: header-only transport, per-route opt-in, one route, user-bound keys without scopes. | F039, F046, F061, F072, F080 | high | Middleware, backend, decorator and the pinned tests agree. |
| C10 | Power Query needs a 401 with WWW-Authenticate: Bearer authorization_uri=..., requests the service host as resource and user_impersonation as scope, and the listed first-party client IDs must be pre-authorised. | F095, F096 | high | Documented by Microsoft Learn pages fetched during research. |
| C11 | The native connector's Web API key is not usable for scheduled refresh; the key should travel as the Basic password. | F094, F093 | medium | Primary docs cover the Web connector and the ApiKeyName transport; the OData-in-Service statement rests on community reports read as search snippets. |
| C12 | Basic credentials refresh a cloud OData feed in the Power BI Service without a gateway. | F093, F100 | low | Contradicted by the connector page ("requires gateway"); supported by the Fabric connector page for Dataflow Gen2 and by community reports only. |
| C13 | Organizational account works for scheduled refresh in the Service against a third-party OData resource in the same tenant. | F095, F099 | medium | The handshake and the Service client id are documented; an end-to-end confirmation for a non-Microsoft resource was not found. |
| C14 | Customers in other Entra tenants can use Organizational account through a multi-tenant app after admin consent. | F097, F098 | low | /common is documented for the challenge, but Microsoft states the data source must be in the same tenant as the Service and multitenant OAuth2 is unsupported; no report of this exact case. |
| C15 | No gateway operated by the provider can serve semantic models in a customer tenant; a custom connector always needs a gateway installed by the customer. | F100, F101 | high | Documented gateway tenancy and custom-connector rules. |
| C16 | navigator-auth can act as the OAuth2 authorization server for a custom connector (authorization code + PKCE, refresh), which is the only OAuth path for customers without Entra. | F060, F078, F100 | medium | The server-side grants are read directly; the connector side is documented in general but untested against this server. |
| C17 | A Key is mandatory per entity type and a synthetic key satisfies Power Query. | F087 | medium | The spec requirement is primary; Power Query behaviour with synthetic or missing keys is not documented. |
| C18 | Power Query folds $select, $filter, $top and $skip and follows @odata.nextLink automatically; it does not fold counts or group-by. | F084, F086 | medium | Folding list is documented; nextLink handling and the exact operator mappings are partly observed, partly unverified. |
| C19 | A hand-written Lark grammar plus lxml CSDL generation is the realistic implementation route. | F092, F037, F015 | medium | Library survey plus existing dependencies; it is a judgement, not a measurement. |
| C20 | Incremental refresh will fold RangeStart/RangeEnd against the endpoint. | F090, F088, F005 | low | Type mismatch between Edm.DateTimeOffset and Date/Time is documented and the pushdown gap exists; no evidence that any typing option folds. |

Distribution: **11** high, **6** medium, **3** low.

> The three low claims (C12, C14, C20) concern Power BI behaviour, not the
> codebase, and C12 decides whether API keys work without a gateway. The
> overall confidence is medium for that reason.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **What does "Gateway" have to cover, i.e. who are the external customers outside your Entra tenant: organisations with their own Power BI Service tenant, Desktop/Excel-only users, or customers willing to install an on-premises data gateway with a custom connector?** — *Resolved*: Gateway para acceso contra el servidor Oauth2 de navigator-auth
  *Resolves claims*: C12, C14, C16

- [x] **May this feature change navigator-auth (new 1.x release with an Entra resource-server verifier, Basic-transported API keys and JWKS cache fixes), or must everything live in QuerySource on top of the current navigator-auth API?** — *Resolved*: si, podemos modificar navigator-auth debe ser una release coordinada
  *Resolves claims*: C7, C9

- [x] **Is the navigator-auth 1.0 API-key model acceptable for Power BI (key bound to a user, no scopes, 90-730 days, revoke + new key instead of rotation), using one service user per customer, or does the brief's per-client / hashed / rotatable key remain a requirement?** — *Resolved*: Si, usaremos api Keys, actualmente las API keys en version 1.0 ya tiene key rotation y creo que scopes
  *Resolves claims*: C9, C11

- [x] **How should an Entra caller be mapped to QuerySource authorisation, given that there is no client entity: tenant id -> a service user with programs, each user (oid) -> an existing navigator user, or tenant id -> a tenant store?** — *Resolved*: b) oid/UPN, usuario de navigator con identity en azure
  *Resolves claims*: C13, C14

- [x] **Which slugs must the first phase expose: only PostgreSQL slugs without mandatory parameters in the default store (typed $metadata available today), or also other drivers, parameterised slugs and tenant stores?** — *Resolved*: b) drivers SQL, incluir postgres y bigquery
  *Resolves claims*: C5, C17, C20

How the answers are read in this proposal:

- **U1**: the path for customers outside Entra is OAuth against the navigator-auth authorization server. With Power BI that is a custom connector, and refresh in the Service then needs an on-premises data gateway in the customer's tenant (F100, F101). This reverses the brief's "no custom connector" decision for that customer group only.
- **U2**: the Entra verifier, the Basic-transported key and the JWKS cache fix land in navigator-auth in a release coordinated with QuerySource.
- **U4**: an Entra caller must already be a navigator user with an Azure identity; there is no per-tenant service identity.
- **U5**: SQL drivers, PostgreSQL and BigQuery included; where `describe_columns` gives no types the schema is declared on the slug.

### Unresolved (defer to spec / implementation)

- [ ] **Do navigator-auth API keys already have rotation and scopes?** — *Owner*: tbd
  *Blocks claims*: C9
  The U3 answer says they do. The `../navigator-auth` checkout (`dev`, 1.1.0) shows create and revoke only, a 90–730 day lifetime and no scope column in `handlers/apikeys.py` (F056); a search for `rotat|scope` in that file after the answer found nothing. QuerySource has 1.0.0 installed.
  *Plausible answers*: a) it lives on a branch or release not in this checkout · b) rotation means create + revoke, and scoping is the QuerySource-side restriction to stored queries from commit `62850062`

- [ ] **Does Basic refresh a cloud OData feed in the Power BI Service without a gateway?** — *Owner*: spike
  *Blocks claims*: C11, C12

- [ ] **Does Organizational account refresh in the Service against this resource, and across tenants?** — *Owner*: spike
  *Blocks claims*: C13, C14

- [ ] **Which date typing lets incremental refresh fold?** — *Owner*: spike
  *Blocks claims*: C20

- [ ] **Which public host and tenant own the resource app registration?** — *Owner*: tbd
  *Blocks claims*: C10

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-188`** — *Rationale*: Localization is high-confidence and the brief already fixes the architecture; the open forks are the five unknowns and three Power BI behaviours that a one-day spike must confirm before the auth tasks are frozen.

### Alternatives

- **`/sdd-brainstorm FEAT-188`** — if the spike shows that Basic needs a gateway, since the non-Entra design would then need rethinking.
- **Manual review** — of the external findings F093–F101 in a browser, because the community forum pages could not be fetched directly.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-188/state.json` |
| Source (raw) | `sdd/state/FEAT-188/source.md` |
| Research plan | `sdd/state/FEAT-188/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-188/findings/F001-*.md` … `F102-*.md` |
| Lane originals | `sdd/state/FEAT-188/findings/.audit/` (106 files) |
| Synthesis (JSON) | `sdd/state/FEAT-188/synthesis.json` |

**Budget consumed** (profile `loose`):
- Files read: 73 / 100
- Grep calls: 22 / 60
- Git calls: 17 / 20
- Wall time: 882s / 900s
- Truncated: **no**

**Deviations from the standard pipeline**:
- An external web-research lane was added with user approval (21 findings, F082–F102), outside the codebase budgets.
- The codebase lane ran as two agents (QuerySource, navigator-auth); agent type `fork` is not available on this host, so lanes ran as general-purpose agents.
- Lane findings were merged on their primary citation only (106 → 102); merging on any shared citation collapsed unrelated topics into one finding.
- Citations were probed by an inline script instead of probe agents: 535 path citations, 495 verified, 29 tagged in the findings' Notes (paraphrased excerpts or hit lists), 11 probe artefacts on directory citations.
- Community forum pages (community.fabric.microsoft.com) returned HTTP 403; their excerpts are search-result paraphrases and are marked as such.

**Mode determination**: `auto` → resolved to `enrichment` (additive verbs in the source).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara / Claude Code |
