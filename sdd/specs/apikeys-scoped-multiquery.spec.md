---
type: feature
base_branch: dev
projects: [querysource]
tags: [api-keys, multiquery, abac, scopes, security, power-bi]
docs:
  policy: none
  pages: []
---

# Feature Specification: Scoped API keys for stored MultiQuery pipelines under strict ABAC

**Feature ID**: FEAT-189
**Date**: 2026-12-28
**Author**: Jesus Lara
**Status**: draft
**Target version**: 5.5.0

---

## 1. Motivation & Business Requirements

### Problem Statement

Power BI reports that read stored MultiQuery slugs (for example `Roadshows_projected_exec`) get 403 when they
authenticate with an API key (`X-API-KEY`, navigator-auth `APIKeyAuth`), while single slugs already work on
`/api/v1/service/queries/{slug}`. This blocks the migration of those reports to API keys.

The rejection is one deliberate gate (`querysource/handlers/tenant.py:326`). Removing it alone would be unsafe: a
stored MultiQuery can write tables, export files and call external systems, and a key has the full reach of its
owner. A key is a long-lived secret stored in reports and gateways, so the design assumes that it leaks. The holder
of a leaked key must be able to run only the pipelines granted to that key, with only the capabilities granted for
each, and must not be able to change what the pipeline does.

The prerequisite fix (`sdd/briefs/multiquery-preflight.brief.md`) is merged on `dev` (PR #708): stored pipelines are
now authorised over HTTP before any child starts, and request conditions cannot redefine a stored entry.

### Goals

- G1. A verified API key can run a stored MultiQuery on `/api/v1/service/queries/{slug}` when it has an explicit
  grant for that pipeline.
- G2. A keyed run needs three things, all checked before anything runs: the owner's permissions, a grant for that
  key on that pipeline, and a grant for each risky capability the pipeline uses.
- G3. A key without a grant runs no stored MultiQuery, even when its owner is superuser.
- G4. Keyed MultiQuery stays disabled when the loaded policies would allow it to a key that no grant names.
- G5. A keyed request cannot change the pipeline: the body may carry only per-child filter conditions and output
  format options.
- G6. Single stored queries behave with a key exactly as today.
- G7. Each keyed run is audited with the capabilities used and the key's device id, never the key.

### Non-Goals (explicitly out of scope)

- v2 and v3 routes: keys stay rejected. Reports move to `/api/v1/service/queries/{slug}`.
- Inline MultiQuery, the query executor and other tenants' routes: still closed to keys.
- Single stored queries keep inheriting the owner's permissions (user decision). The default deny covers only the
  new MultiQuery actions.
- Key rotation itself (navigator-auth FEAT-144).
- Session and bearer callers: nothing changes for them. Their MultiQuery children still run without a forwarded
  identity (tracked by the `multiquery-preflight` brief, "Not covered here").
- Deferred: Phase 2, scopes stored on the key in navigator-auth (shown at creation, copied on rotation, exposed as
  verified request evidence; QuerySource then requires the scope and the policy) — built when navigator-auth
  delivers it as a new feature after its FEAT-144 (§8 Q1). Phase 1 (this spec) keeps grants in QuerySource policies.
- Deferred: a separate capability per source type or per destination — justified when one deployment needs to
  grant S3 export but not SharePoint export through the same pipeline.
- Deferred: denying unknown top-level pipeline option keys — the executor ignores them today, so they cannot act.

---

## Governing Decisions

- decision audit not configured in this repository

---

## 2. Architectural Design

### Overview

Per-key scopes are ABAC policies in QuerySource (Phase 1). The feature adds six **capability actions**, evaluated
only for keyed requests, with the **parent slug** as resource. A key allowed to write through one pipeline cannot
write through another.

| Action | Needed when the stored pipeline… | The owner must also hold (unchanged checks) |
|---|---|---|
| `slug:multi_execute` | always | `slug:execute` on the parent and on every child |
| `slug:multi_source` | has `files` or `sources` entries | `slug:execute` on each file key |
| `slug:multi_raw` | has a raw SQL child (`query` without `slug`) | `raw_query:execute` |
| `slug:multi_export` | has an `Output` step `ToS3` or `ToSharepoint`, or a `GoogleMaps` transform | — |
| `slug:multi_write` | has an `Output` step `Table`, `TableOutput`, `tableOutput`, `DWH`, `TableDelete` or `ExecuteSQL`, or a child with a pre/post-hook | `datasource:use` on `pg_admin` for `TableDelete`, `ExecuteSQL` and hooks |
| `slug:multi_remote` | has a child with `remote` set | — |

A step, source type or transform that the classifier does not know is refused for keys.

A keyed request to a stored MultiQuery passes these checks, in this order, before any child starts:

1. **Route and identity** (unchanged): only `service_query` accepts keys; the key must be verified and PBAC must
   be active (`querysource/handlers/tenant.py:276-305`).
2. **Parent slug**, with the real request: `slug:execute` (`_prepare`, `tenant.py:209`).
3. **Body allowlist**: every top-level key of the JSON body must be a child alias of the stored pipeline. Format
   options (`_csv_options`, `_output_options`, `_graph_options`, `no_return`) are removed by the handler before
   this check. Anything else answers 400. Reserved keys inside a child's conditions are already rejected
   (`RESERVED_CONDITION_KEYS`).
4. **Owner ceiling**: the handler passes `principal=` to `MultiQS`, built from the key owner's claims. `MultiQS`
   then runs its existing owner-only preflight (`_preflight_principal`) and forwards the identity to each child.
   A key-specific allow can never give more than the owner has.
5. **Key decision**, with the real request, inside the existing `authorize` callback:
   a. the key's verified identity evidence (owner, device) must be on the request;
   b. **pinned-grant probe**: the same owner with a device id that no policy can name must be *denied*
      `slug:multi_execute` on this slug. If it is allowed, the loaded policies grant the action without naming the
      key (missing deny file, `baseline.yaml`, an owner-wide grant), and the request is refused with 403;
   c. each capability action of the loaded pipeline is evaluated on the parent slug;
   d. the existing checks run unchanged (children, files, raw, write gate, ownership), so a key-specific deny on
      any child still applies.

Status codes: a policy denial answers 404, as every PBAC denial does today. A refusal that is not a policy
decision (probe failed, missing key evidence, unknown step) answers 403. A body that fails the allowlist answers 400.

A shipped policy file denies the six actions to every API key, above `admin_full_access`. Grants name the key by
owner and device and sit above the deny. Grants must be device-pinned: the probe refuses an owner-wide grant.

### Component Diagram

```
X-API-KEY ─→ query_middleware ─→ TenantQueryHandler.service_query ─→ .query ─→ _prepare (slug:execute)
                  │ (opt-in marker, audit)                                │
                  │                                                      └─ provider == "multi"
                  │                                                              │
                  │                                         QueryHandler.query (body allowlist, principal=)
                  │                                                              │
                  │                                    MultiQS.query ── loads the stored definition
                  │                                         │  1. _preflight_principal  (owner ceiling)
                  │                                         │  2. authorize(queries, files, sources, options)
                  │                                         │        └─ QueryHandler._authorize_pipeline
                  │                                         │              ├─ _authorize_key: evidence, probe,
                  │                                         │              │     pipeline_capabilities → _enforce_pbac
                  │                                         │              └─ existing preflights (unchanged)
                  │                                         └─ children start only after 1 and 2
                  └─ _finish: usage audit + capabilities + key device
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `TenantQueryHandler.query` | modifies | the unconditional 403 for keyed stored multis is removed |
| `QueryHandler.query` | modifies | body allowlist and `principal=` for keyed requests; `QueryAccessDenied` → 404 |
| `QueryHandler._authorize_pipeline` | extends | receives `sources`; runs the key decision first |
| `MultiQS` `authorize` callback | modifies | signature gains `sources` |
| `MultiQS._preflight_principal` | uses | owner ceiling, unchanged |
| `principal_from_session` | uses | builds the owner `QSPrincipal` from the key claims |
| `enforcement.resolve_evaluator` / `build_eval_context` / `evaluate` | uses | pinned-grant probe |
| `query_log._finish` | modifies | two audit fields |
| navigator-auth `SubjectSpec.auth_methods` / `api_keys` | uses | policy selectors, navigator-auth ≥ 1.1.0 |

### Data Models

`policies/apikeys.yaml` (new, shipped):

```yaml
version: "1.0"
defaults:
  effect: deny
policies:
  - name: apikey_multiquery_default_deny
    effect: deny
    resources: ["slug:*"]
    actions:
      - "slug:multi_execute"
      - "slug:multi_source"
      - "slug:multi_raw"
      - "slug:multi_export"
      - "slug:multi_write"
      - "slug:multi_remote"
    subjects:
      auth_methods: ["apikey"]
    priority: 500
    enforcing: true

  # Grant example (commented in the shipped file). One policy per key and pipeline.
  # - name: powerbi_roadshows_key
  #   effect: allow
  #   resources: ["slug:Roadshows_projected_exec"]
  #   actions: ["slug:multi_execute"]
  #   subjects:
  #     auth_methods: ["apikey"]
  #     api_keys:
  #       - user_id: 1234
  #         device_id: "0b6f2c1e-…"
  #   priority: 600
  #   enforcing: true
```

Audit fields added to the `querysource.query.usage` event, only for keyed runs:
`querysource.capabilities` (sorted action suffixes joined by `,`, for example `multi_execute,multi_source`) and
`querysource.api_key.device` (the device id).

### New Public Interfaces

One function and three constants in `querysource.queries.multi` (see §3 Module 1). No new route, class or setting.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Pipeline capability classifier | R7 | `_output_step_names` — verified: `querysource/queries/multi/__init__.py:119`; `_declares_hooks` — verified: `querysource/queries/multi/__init__.py:68`; `SOURCE_REGISTRY` — verified: `querysource/queries/multi/sources/__init__.py:35`. Nothing classifies a pipeline by capability: Does NOT Exist `querysource.queries.multi.pipeline_capabilities` (query: `grep -rn "multi_execute\|pipeline_capabilities\|LOCAL_TRANSFORMS" querysource/ --include=*.py`) | G2, AC 4, AC 5, AC 9 | 1 function, 3 constants | ~60 |
| M2: Authorize callback carries sources | R6 | MODIFY rows `querysource/queries/multi/__init__.py:270` and `:614` in §6 Edit Sites | G2, AC 4 | one argument at two sites | ~4 |
| M3: Keyed authorization in the HTTP handlers | R7 | `QueryHandler._authorize_pipeline` — verified: `querysource/handlers/multi.py:223`; `AbstractHandler._enforce_pbac` — verified: `querysource/handlers/abstract.py:335`; `principal_from_session` — verified: `querysource/semantic/governance.py:17`; `resolve_evaluator`, `build_eval_context`, `evaluate` — verified: `querysource/auth/enforcement.py:70`. No key-specific decision exists: Does NOT Exist `QueryHandler._authorize_key` and any read of `AUTH_API_KEY_IDENTITY_KEY` (query: `grep -rn "AUTH_API_KEY_IDENTITY_KEY\|_authorize_key" querysource/ --include=*.py`) | G1–G6, AC 1–AC 8, AC 10 | 1 method, 3 small edits | ~75 |
| M4: Shipped default deny and version floor | R7 | policy loader reads every `*.yaml` in `QS_POLICY_PATH` — verified: `querysource/auth/pbac.py:80`. No shipped policy selects by credential: Does NOT Exist any `auth_methods` or `api_keys` selector under `policies/` (query: `grep -rn "auth_methods\|api_keys" policies/`) | G3, G4, AC 1, AC 11 | 1 policy file, 1 version bound | ~35 |
| M5: Audit fields for keyed runs | R6 | MODIFY row `querysource/queries/query_log.py:82` in §6 Edit Sites | G7, AC 12 | two fields at one site | ~8 |
| M6: Hardening guide | R6 | MODIFY row `policies/HARDENING.md:327` in §6 Edit Sites | G1, AC 13 | documentation only | ~0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 3 · deferred 3 · est. new LOC 182

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Pipeline capability classifier | yes | signature, constants and the classification table in §2 are fixed | — |
| M2: Authorize callback carries sources | yes | argument order `(queries, files, sources, options)` fixed | — |
| M3: Keyed authorization in the HTTP handlers | no | — | handler control flow and status mapping are design decisions; the probe call itself is confirmed (§8 Q3) |
| M4: Shipped default deny and version floor | no | — | touches the exclusive `pyproject.toml` / `uv.lock`; the policy semantics are confirmed (§8 Q4) |
| M5: Audit fields for keyed runs | yes | field names and sources fixed in §2 | — |
| M6: Hardening guide | yes | content listed in Module 6 | — |

### Module 1: Pipeline capability classifier
- **Path**: `querysource/queries/multi/__init__.py`, `tests/multi/test_pipeline_capabilities.py`
- **Responsibility**: Tell which capability actions a loaded pipeline needs; refuse what it cannot classify.
- **Depends on**: existing helpers in the same file
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # querysource/queries/multi/__init__.py  (modifies; add after pipeline_requires_write_grant, :164)

  #: Output steps that send data outside the databases (need ``slug:multi_export``).
  EXPORT_DESTINATIONS: frozenset[str] = frozenset({"ToS3", "ToSharepoint"})

  #: Output steps that write to a database or DWH (need ``slug:multi_write``).
  #: Superset of WRITE_DESTINATIONS (verified: querysource/queries/multi/__init__.py:116).
  KEYED_WRITE_DESTINATIONS: frozenset[str] = WRITE_DESTINATIONS | frozenset(
      {"Table", "TableOutput", "tableOutput", "DWH"}
  )

  #: Transform steps that run in-process on the DataFrame (no capability needed).
  LOCAL_TRANSFORMS: frozenset[str] = frozenset({
      "correlation", "crosstab", "DropCols", "FilterCols", "Forecast", "Map", "NormalizeColumns",
      "pivot", "PluckCols", "tDiff", "tExplode", "tOrder", "tPandas",
  })


  def pipeline_capabilities(queries: Mapping[str, Any], files: Mapping[str, Any],
                            sources: Sequence[Mapping[str, Any]], options: Mapping[str, Any]) -> frozenset[str]:
      """Return the capability actions a loaded MultiQuery pipeline needs for an API key.

      Always includes ``slug:multi_execute``. Adds ``slug:multi_source`` for any file or source,
      ``slug:multi_raw`` for a child with ``query`` and no ``slug``, ``slug:multi_remote`` for a child
      with a truthy ``remote``, ``slug:multi_write`` for a KEYED_WRITE_DESTINATIONS Output step or a child
      that declares hooks (_declares_hooks, verified: :68), and ``slug:multi_export`` for an
      EXPORT_DESTINATIONS Output step or a ``GoogleMaps`` transform.

      Args:
          queries: The pipeline ``queries`` mapping (alias -> entry).
          files: The pipeline ``files`` mapping.
          sources: The normalized ``sources`` list (``[{source_type: config}, …]``).
          options: The remaining pipeline options (``Transform``, ``Output``, …).

      Returns:
          The set of ``slug:multi_*`` action names.

      Raises:
          ValueError: For an Output step outside EXPORT_DESTINATIONS | KEYED_WRITE_DESTINATIONS, a source
              type outside SOURCE_REGISTRY (verified: querysource/queries/multi/sources/__init__.py:35),
              a Transform name outside LOCAL_TRANSFORMS | {"GoogleMaps"}, or a malformed ``Output`` /
              ``Transform`` value. The message names the step, never its configuration.
      """
  ```

### Module 2: Authorize callback carries sources
- **Path**: `querysource/queries/multi/__init__.py`
- **Responsibility**: Give the authorizer the `sources` list it does not receive today.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # querysource/queries/multi/__init__.py  (modifies :270 and :614)
  class MultiQS(BaseQuery):  # verified: querysource/queries/multi/__init__.py:249
      def __init__(
              self, ...,
              authorize: "Callable[[dict, dict, list, dict], Awaitable[None]] | None" = None,  # was [dict, dict, dict]
              **kwargs
      ): ...

      # in query(), :614 — same objects that run below:
      #   await self._authorize(self._queries or {}, self._files or {}, self._sources or [], self._options or {})
  ```

### Module 3: Keyed authorization in the HTTP handlers
- **Path**: `querysource/handlers/multi.py`, `querysource/handlers/tenant.py`, `tests/auth/test_apikey_multiquery.py`
- **Responsibility**: Open stored MultiQuery to keys only through the checks of §2. The gate removal in
  `tenant.py` and the key decision in `multi.py` land in the same commit; neither is safe alone.
- **Depends on**: Module 1 (`pipeline_capabilities`), Module 2 (callback signature)
- **Interface Skeleton**:
  ```python
  # querysource/handlers/multi.py  (modifies)
  class QueryHandler(AbstractHandler):  # verified: querysource/handlers/multi.py:46

      async def _authorize_key(
          self, request: web.Request, queries: dict, files: dict, sources: list, options: dict,
          *, body_keys: frozenset[str],
      ) -> None:
          """Decide whether this API key may run this stored pipeline. Trust boundary: runs before any child.

          Steps, in order; the first failure stops the run:
          1. ``body_keys - queries.keys()`` must be empty, else ``web.HTTPBadRequest``.
          2. ``request[AUTH_API_KEY_IDENTITY_KEY]`` must be an ``(owner_id, device_id)`` pair, else
             ``web.HTTPForbidden``.
          3. Pinned-grant probe: evaluate ``slug:multi_execute`` on the parent slug with the same owner and
             the nil UUID as device (resolve_evaluator / build_eval_context / evaluate, verified:
             querysource/auth/enforcement.py:70,103,122). Allowed means the policies do not pin the grant
             to a key: log a warning and raise ``web.HTTPForbidden``.
          4. ``pipeline_capabilities(...)``; ``ValueError`` becomes ``web.HTTPForbidden`` (logged with the
             step name).
          5. ``self._enforce_pbac(request, ResourceType.SLUG, parent_slug, action)`` for each capability, in
             sorted order (verified: querysource/handlers/abstract.py:335); a denial is ``web.HTTPNotFound``.
          6. Store the sorted capability suffixes on ``request["qs_capabilities"]`` for the audit.

          The parent slug is ``request.match_info["slug"]`` without its ``:format`` suffix.
          Never logs the key, the body or policy names to the client.

          Raises:
              web.HTTPBadRequest, web.HTTPForbidden, web.HTTPNotFound: as described above.
          """

      async def _authorize_pipeline(
          self, request: web.Request, queries: dict, files: dict, sources: list, options: dict,
          *, body_keys: frozenset[str] = frozenset(),
      ) -> None:  # modifies :223 — adds ``sources`` and ``body_keys``
          """Check every resource of a loaded stored pipeline before it runs.

          For a request whose ``AUTH_MECHANISM_KEY`` is ``AUTH_MECHANISM_APIKEY`` it first awaits
          ``_authorize_key``. The existing checks then run unchanged for every caller.
          """

      # in query(), :571-:582 — for a keyed request only:
      #   principal=principal_from_session(request.get("user_session"))   # verified: semantic/governance.py:17
      #     (None for a keyed request -> web.HTTPForbidden before MultiQS is built)
      #   authorize=functools.partial(self._authorize_pipeline, request, body_keys=frozenset(options)) if slug else None
      #     (``options`` here is the body after the format keys were removed, before MultiQS pops from it)
      # in the except chain after ``await qs.query()`` (:585), before the QueryException branch (:704):
      #   except QueryAccessDenied -> raise web.HTTPNotFound()      # verified: querysource/exceptions.pyx:63
  ```
  ```python
  # querysource/handlers/tenant.py  (modifies :326-:327)
  # Remove the two lines:
  #     if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
  #         raise web.HTTPForbidden()
  # and update the service_query docstring (:278). Imports stay: service_query still uses them (:279).
  ```

### Module 4: Shipped default deny and version floor
- **Path**: `policies/apikeys.yaml`, `pyproject.toml`
- **Responsibility**: Deny the six actions to every key by default; require the navigator-auth release that has
  credential selectors.
- **Depends on**: none
- **Interface Skeleton**: the policy document in §2 Data Models, verbatim, with the grant example commented.
  `pyproject.toml:116` becomes `"navigator-auth[otel]>=1.1.0,<2",` and `uv.lock` is refreshed with `uv lock`.

### Module 5: Audit fields for keyed runs
- **Path**: `querysource/queries/query_log.py`
- **Responsibility**: Add `querysource.capabilities` and `querysource.api_key.device` to the usage event.
- **Depends on**: Module 3 (it sets `request["qs_capabilities"]`)
- **Interface Skeleton**:
  ```python
  # querysource/queries/query_log.py  (modifies _finish, after :82)
  #   capabilities = request.get("qs_capabilities")          -> fields["querysource.capabilities"] = ",".join(...)
  #   identity = request.get(AUTH_API_KEY_IDENTITY_KEY)      -> fields["querysource.api_key.device"] = identity[1]
  # Both only when present and well-formed; the device goes through _identifier() like slug and tenant.
  # The X-API-KEY header value is never read here.
  ```

### Module 6: Hardening guide
- **Path**: `policies/HARDENING.md`
- **Responsibility**: Replace the statement that stored MultiQuery is out of key scope (`:327-:332`) with: the six
  actions and when each is needed; the default deny and why grants must be device-pinned and `enforcing` with a
  higher priority; a grant example; the rotation procedure (a rotated key has a new `device_id`, so update the
  grant during the grace period); the recommendation to issue report keys to a dedicated low-privilege user; the
  403 answers and their causes; the navigator-auth 1.1.0 requirement. Add the six actions to "Acciones en uso"
  (`:35`). Written in Spanish, like the rest of the file.
- **Depends on**: Modules 3 and 4

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_read_only_pipeline_needs_only_execute` | M1 | slug children and local transforms give `{slug:multi_execute}` |
| `test_capability_per_feature` (parametrized) | M1 | files, sources, raw child, remote child, hooks, each Output step and `GoogleMaps` map to the action in §2 |
| `test_unknown_output_source_or_transform_is_refused` | M1 | each unknown name raises `ValueError` without echoing its config |
| `test_malformed_output_or_transform_is_refused` | M1 | a non-list `Output` or `Transform` raises `ValueError` |
| `test_every_registered_destination_is_classified` | M1 | every key of `DESTINATION_REGISTRY` is in `EXPORT_DESTINATIONS \| KEYED_WRITE_DESTINATIONS` |
| `test_every_transform_module_is_classified` | M1 | every module in `transformations/` is in `LOCAL_TRANSFORMS` or is `GoogleMaps` |
| `test_body_key_outside_children_is_400` | M3 | `queries`, `files`, `sources`, `Output` or an unknown alias in a keyed body answers 400; nothing runs |
| `test_missing_key_evidence_is_403` | M3 | keyed mechanism without the identity pair answers 403 |
| `test_probe_refuses_unpinned_policies` | M3 | with only an allow-all policy loaded, the keyed run answers 403 |
| `test_capability_denied_is_404_and_nothing_runs` | M3 | a grant for `multi_execute` only, pipeline with a write step: 404, no child started |
| `test_unknown_step_is_403` | M3 | classifier `ValueError` becomes 403 |
| `test_session_caller_skips_key_decision` | M3 | a session request never calls `_authorize_key` and passes no principal |
| `test_shipped_apikeys_policy_denies_every_key` | M4 | the shipped `policies/apikeys.yaml` loads in the real evaluator and denies the six actions to a key whose owner is in `superuser` |
| `test_usage_event_has_capabilities_and_device` | M5 | both fields present for a keyed run, absent for a session run; the key value appears nowhere |

> The M5 row is kept although M5 is a single-site change (ladder warning L9): it checks a security
> property of the new fields, that the key value never reaches the audit event.

### Integration Tests
| Test | Description |
|---|---|
| `test_key_without_grant_cannot_run_stored_multi` | replaces `test_key_cannot_dispatch_stored_multi`: shipped deny loaded, owner in `superuser`: denied, no child started, audit `ERROR` |
| `test_granted_key_runs_stored_multi` | device-pinned grant above the deny: 200, `MultiQS` built with a principal and the authorizer |
| `test_owner_wide_grant_is_refused` | a grant with `user_id` and no `device_id`: 403 (probe) |
| `test_key_specific_deny_on_child_applies` | a deny on one child for `auth_methods: [apikey]`: 404 although the owner is allowed (guards C7) |
| `test_owner_ceiling_applies` | key granted, owner lacks `slug:execute` on one child: 404 |
| `test_wildcard_baseline_does_not_open_keys` | `baseline.yaml` + `defaults.yaml` + `apikeys.yaml`: an ungranted key is denied (guards C9) |
| `test_single_slug_with_key_unchanged` | the existing `test_key_uses_owner_and_no_session` still passes untouched |
| `test_key_restrictions` | unchanged: only GET and POST of the service route carry the opt-in marker |

### Validation Contract

tests:
- tests/multi/test_pipeline_capabilities.py
- tests/auth/test_apikey_multiquery.py
- tests/auth/test_service_apikey.py
- tests/handlers/test_multiquery_stored_preflight.py
- tests/handlers/test_multiquery_pbac_smoke.py
- tests/multi/test_multiqs_principal.py
- tests/tenants/test_tenant_policy_preflight.py
- tests/test_multiquery_write_gate_http.py
- tests/test_multiquery_hooks_gate_http.py
markers: none

### Test Data / Fixtures

```python
# tests/auth/test_apikey_multiquery.py — extends the pattern of tests/auth/test_service_apikey.py:37
# Real navigator-auth middleware and PBAC evaluator; policies written to tmp_path.
# backend.authorize is an AsyncMock there, so it does not set the identity evidence. The fixture must set
# it the way APIKeyAuth.authorize does (navigator-auth 1.1.0 backends/api.py:261):
#     request[conf.AUTH_API_KEY_IDENTITY_KEY] = (7, "0b6f2c1e-0000-4000-8000-000000000001")
# through a side_effect on backend.authorize.
# The stored pipeline is a SimpleNamespace(runtime=SimpleNamespace(provider="multi", query_raw=<json>)).
# Children are replaced by fakes; no database, network or worker is used.
```

---

## 5. Acceptance Criteria

- [ ] AC 1. A key without a grant runs no stored MultiQuery, even when its owner is in `superuser`; no child starts.
- [ ] AC 2. With a device-pinned grant for `slug:multi_execute`, a read-only stored MultiQuery answers 200 on
      GET and POST of `/api/v1/service/queries/{slug}`.
- [ ] AC 3. With a grant, one denied child or one denied capability means that nothing runs and nothing is written.
- [ ] AC 4. Each capability of §2 is required exactly when the stored pipeline uses the corresponding feature.
- [ ] AC 5. An unknown Output step, source type or transform refuses the keyed run (403).
- [ ] AC 6. A key-specific deny applies to every child, and the owner's permissions are a ceiling for the key.
- [ ] AC 7. A keyed body cannot add `queries`, `files`, `sources`, `Output`, hooks, `remote` or `worker`.
- [ ] AC 8. Keyed MultiQuery is refused (403) when the loaded policies allow the action to a key that no grant
      names: missing `apikeys.yaml`, `baseline.yaml` alone, or an owner-wide grant.
- [ ] AC 9. Every destination in `DESTINATION_REGISTRY` and every transform module is classified; a test fails
      when a new one is added without classification.
- [ ] AC 10. Session and bearer requests to stored MultiQuery behave as before this feature (same checks, same
      status codes, no principal forwarded).
- [ ] AC 11. Single stored queries behave with a key exactly as today; v2, v3, inline MultiQuery, the executor
      and other tenants' routes still answer 403 to a key.
- [ ] AC 12. The usage audit event of a keyed MultiQuery run carries the capabilities and the device id, and
      never the key.
- [ ] AC 13. `policies/HARDENING.md` documents the actions, the default deny, a grant example and rotation.
- [ ] AC 14. `pyproject.toml` requires `navigator-auth[otel]>=1.1.0,<2`.
- [ ] AC 15. Every test in the Validation Contract passes; `ruff check` passes on the changed files.
- [ ] AC 16. No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `218554ff` (dev, 2026-12-28). navigator-auth lines marked **[1.1.0 wheel]** were read from the
> PyPI wheel `navigator_auth-1.1.0-cp312-cp312-manylinux_2_28_x86_64.whl`, not from this repository's
> environment, which has navigator-auth **1.0.0** installed (see §7).

### Verified Imports
```python
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT  # verified: querysource/handlers/tenant.py:12
from navigator_auth.conf import AUTH_API_KEY_IDENTITY_KEY  # [1.1.0 wheel] navigator_auth/conf.py:127 — ImportError on 1.0.0
from navigator_auth.decorators import allow_apikeys         # verified: querysource/handlers/tenant.py:13
from querysource.queries.multi import WRITE_DESTINATIONS, _declares_hooks, _output_step_names  # verified: querysource/handlers/multi.py:24
from querysource.queries.multi.sources import SOURCE_REGISTRY   # verified: querysource/queries/multi/sources/__init__.py:35
from querysource.outputs.destinations import DESTINATION_REGISTRY, get_destination  # verified: querysource/outputs/destinations/__init__.py:198,254
from querysource.semantic.governance import principal_from_session  # verified: querysource/semantic/governance.py:17
from querysource.auth.enforcement import resolve_evaluator, build_eval_context, evaluate, enforce_principal  # verified: querysource/auth/enforcement.py:70,103,122,151
from querysource.auth import ResourceType                    # verified: querysource/handlers/multi.py:10
from querysource.exceptions import QueryAccessDenied          # verified: querysource/exceptions.pyx:63 (code=404)
```

### Existing Class Signatures
```python
# querysource/handlers/tenant.py
class TenantQueryHandler(AbstractHandler):
    async def _prepare(self, request) -> tuple[LoadedDefinition, bool]:        # line 200; slug:execute at 209
    @allow_apikeys()
    async def service_query(self, request) -> web.StreamResponse:              # line 277; sets request["user_session"] at 299
    async def query(self, request) -> web.StreamResponse:                      # line 307
        # 325  if is_multi:
        # 326      if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
        # 327          raise web.HTTPForbidden()
        # 330      return await QueryHandler().query(request)

# querysource/handlers/multi.py
def _has_raw_child(queries: object) -> bool:                                   # line 31
class QueryHandler(AbstractHandler):                                           # line 46
    async def _preflight_multiquery(self, request, slugs: list, files: list, has_raw_query: bool,
                                    *, write_access: bool = False) -> None:    # line 48; denial -> web.HTTPNotFound
    async def _preflight_multiquery_owned(self, request, slugs: list, files: list, has_raw_query: bool) -> None:  # line 138
    async def _authorize_pipeline(self, request, queries: dict, files: dict, options: dict) -> None:  # line 223
    async def query(self, request) -> web.StreamResponse:                      # line 423
        # 450  self.no_return = options.pop('no_return', False)
        # 489-511 pop _csv_options / _output_options / _graph_options from options
        # 571  qs = MultiQS(slug=slug, queries=_queries, files=_files, query=options, conditions=data,
        #                   user_session=_user_session, identity_context=..., tenant=_tenant,
        #                   definition=request.get('qs_definition'),
        # 581                authorize=functools.partial(self._authorize_pipeline, request) if slug else None)
        # 584  result, options = await qs.query()
        # 585  except web.HTTPException: raise
        # 704  except (QueryException, DriverError) as qe:
    # For a slug request ``data = options`` (line 465): conditions and query are the same dict object.

# querysource/handlers/abstract.py
class AbstractHandler:
    async def _get_user_session(self, request) -> Optional[SessionData]:        # line 313
    async def _enforce_pbac(self, request, resource_type, resource_name: str, action: str) -> None:  # line 335; deny -> web.HTTPNotFound
    async def _enforce_owned_slug(self, request, identity: QueryIdentity, action: str) -> None:      # line 370

# querysource/queries/multi/__init__.py
def _declares_hooks(cfg: object) -> bool:                                      # line 68
RESERVED_CONDITION_KEYS: frozenset[str]                                        # line 74
def _reject_reserved_conditions(name: str, conditions: object) -> None:        # line 79; raises DriverError
WRITE_DESTINATIONS: frozenset[str] = frozenset({"TableDelete", "ExecuteSQL"})  # line 116
def _output_step_names(output: object) -> set[str]:                            # line 119
def pipeline_requires_write_grant(pipeline: object) -> bool:                   # line 164
class MultiQS(BaseQuery):                                                      # line 249
    def __init__(self, slug=None, queries=None, files=None, query=None, conditions=None, request=None,
                 loop=None, user_session=None, *, tenant=None, definition=None, principal=None,
                 identity_context=None,
                 authorize: "Callable[[dict, dict, dict], Awaitable[None]] | None" = None, **kwargs)  # line 255; authorize at 270
    async def _preflight_principal(self) -> None:                              # owner-only checks; no-op without principal (line 462)
    async def query(self):                                                     # line 508
        # 535  parent slug: enforce_principal(..., "slug:execute") when a principal is set
        # 579-590  stored definition replaces _options, _queries, _files, _sources
        # 611  await self._preflight_principal()
        # 614  await self._authorize(self._queries or {}, self._files or {}, self._options or {})
        # 716  is_remote = query.pop("remote", False)
        # 774  ThreadQuery(..., principal=self._principal)
        # 1012 'GoogleMaps' transform; 1026 get_transform_module(s_name)
        # 1089 destination_cls = get_destination(step_name)

# querysource/interfaces/queries.py:125 — request= together with principal= raises ValueError.
# QueryHandler.query does not pass request= to MultiQS, so principal= is accepted there.

# querysource/auth/enforcement.py
def resolve_evaluator(request: web.Request | None, *, detached: bool) -> tuple[bool, Any]:           # line 70
def build_eval_context(*, userinfo: dict, user: Any, session: Any, request: web.Request | None = None) -> Any:  # line 103
async def evaluate(evaluator, ctx, resource_type, resource_name: str, action: str) -> AccessDecision:  # line 122
async def enforce_principal(principal, resource_type, resource_name, action, *, tenant=None, logger=None) -> AccessDecision:  # line 151; request=None at 194

# querysource/semantic/governance.py
def principal_from_session(session: Any | None) -> QSPrincipal | None:         # line 17

# querysource/queries/query_log.py
async def _finish(request, operation, slug, status, elapsed) -> None:          # builds ``fields``; actor at line 82
def query_middleware(operations) -> ...:                                       # line 90; key gate at 107-111

# querysource/outputs/destinations/__init__.py — DESTINATION_REGISTRY keys:
#   "tableOutput", "TableOutput" (199-200), "ToSharepoint" (207), "ToS3" (215), "Table" (223),
#   "TableDelete" (231), "ExecuteSQL" (239), "DWH" (247)
# querysource/queries/multi/sources/__init__.py:35 — SOURCE_REGISTRY keys: AirtableSource, OneDriveSource,
#   SharepointSource, SmartSheetSource, S3Source, TableSource, ParquetFileSource, ParquetS3Source, ParquetGCSSource
# querysource/queries/multi/transformations/ — modules: correlation, crosstab, DropCols, FilterCols, Forecast,
#   Map, NormalizeColumns, pivot, PluckCols, tDiff, tExplode, tOrder, tPandas; package google/ (GoogleMaps)

# navigator-auth [1.1.0 wheel]
# navigator_auth/abac/policies/resources.py
class SubjectSpec:                                                             # line 183
    auth_methods: Optional[Set[str]] = None                                   # line 190; values from _AUTH_METHODS (133)
    api_keys: Optional[Set[tuple[int, Optional[str]]]] = None                 # line 191
    # YAML: subjects.auth_methods: ["apikey"]; subjects.api_keys: [{user_id: <int>, device_id: "<uuid>"}] (261-273)
# navigator_auth/abac/context.py
def snapshot_request_credentials(request, user, userinfo) -> tuple[Optional[str], Optional[tuple[int, str]]]:  # line 217
#   EvalContext stores them as store["auth_mechanism"], store["api_key_identity"]                    # line 354
# navigator_auth/backends/api.py:261
#   request[AUTH_API_KEY_IDENTITY_KEY] = (int(row["user_id"]), str(row["device_id"]).lower())
# navigator_auth/abac/policies/evaluator.py:516 — the evaluator reads ctx.api_key_identity; it is part of the cache key (558)
```

Shipped policies: `policies/baseline.yaml:21` `authenticated_allow_all` (resources `*:*`, actions `*`, priority 1,
`enforcing: false`); `policies/defaults.yaml:7` `admin_full_access` (explicit action list, priority 100,
`enforcing: true`). Engine rules: `policies/HARDENING.md:17-20` (an enforcing policy with the highest priority
decides; actions match exactly or `*`).

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `pipeline_capabilities` | `_output_step_names`, `_declares_hooks`, `SOURCE_REGISTRY` | function calls / membership | `querysource/queries/multi/__init__.py:119`, `:68`; `sources/__init__.py:35` |
| `QueryHandler._authorize_key` | `AbstractHandler._enforce_pbac` | one call per capability | `querysource/handlers/abstract.py:335` |
| `QueryHandler._authorize_key` | `resolve_evaluator`, `build_eval_context`, `evaluate` | pinned-grant probe | `querysource/auth/enforcement.py:70` |
| `QueryHandler.query` | `MultiQS(principal=…)` | constructor keyword | `querysource/queries/multi/__init__.py:268` |
| `QueryHandler.query` | `principal_from_session` | function call | `querysource/semantic/governance.py:17` |
| `MultiQS.query` | `authorize` callback | awaited with four arguments | `querysource/queries/multi/__init__.py:614` |
| `_finish` | `request["qs_capabilities"]`, `request[AUTH_API_KEY_IDENTITY_KEY]` | request mapping | `querysource/queries/query_log.py:82` |

### Does NOT Exist (Anti-Hallucination)
- ~~`querysource.queries.multi.pipeline_capabilities`~~, ~~`EXPORT_DESTINATIONS`~~, ~~`KEYED_WRITE_DESTINATIONS`~~,
  ~~`LOCAL_TRANSFORMS`~~ — added by Module 1 (query: `grep -rn "multi_execute\|pipeline_capabilities\|LOCAL_TRANSFORMS" querysource/ --include=*.py`, empty)
- ~~`QueryHandler._authorize_key`~~ and any read of ~~`AUTH_API_KEY_IDENTITY_KEY`~~ in `querysource/` — added by
  Module 3 (query: `grep -rn "AUTH_API_KEY_IDENTITY_KEY\|_authorize_key" querysource/ --include=*.py`, empty)
- ~~any `auth_methods` or `api_keys` selector under `policies/`~~ (query: `grep -rn "auth_methods\|api_keys" policies/`, empty)
- ~~`policies/apikeys.yaml`~~ — added by Module 4
- ~~`SubjectSpec.auth_methods` / `SubjectSpec.api_keys` in the installed navigator-auth 1.0.0~~ — only from 1.1.0
  (`.venv/lib/python3.12/site-packages/navigator_auth/abac/policies/resources.py:128` has neither)
- ~~`.venv/lib/python3.11/…`~~ — the proposal's paths; this repository's environment is Python 3.12
- ~~`slug:multi_*` in navigator-auth `ActionType`~~ — QuerySource actions are plain strings; do not add enum members
- ~~`MultiQS(request=…, principal=…)`~~ — raises `ValueError` (`querysource/interfaces/queries.py:125`)
- ~~a `DWHDestination` step name~~ — the registered step name is `"DWH"`
- ~~per-key scopes on the key~~ (`Guardian.has_scope` is for OAuth2 tokens) — Phase 2, navigator-auth

### Edit Sites (Blueprint Anchors)

Verified against: `218554ff`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/queries/multi/__init__.py` | MODIFY | `def pipeline_requires_write_grant(pipeline: object) -> bool:` | `__init__.py:164` | 1 |
| `querysource/queries/multi/__init__.py` | MODIFY | `authorize: "Callable[[dict, dict, dict], Awaitable[None]] \| None" = None,` | `__init__.py:270` | 1 |
| `querysource/queries/multi/__init__.py` | MODIFY | `await self._authorize(self._queries or {}, self._files or {}, self._options or {})` | `__init__.py:614` | 1 |
| `querysource/handlers/multi.py` | MODIFY | `async def _authorize_pipeline(` | `multi.py:223` | 1 |
| `querysource/handlers/multi.py` | MODIFY | `authorize=functools.partial(self._authorize_pipeline, request) if slug else None,` | `multi.py:581` | 1 |
| `querysource/handlers/tenant.py` | MODIFY | `if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:` | `tenant.py:326` | 1 |
| `querysource/queries/query_log.py` | MODIFY | `actor = session_userinfo(request.get("user_session")).get("user_id")` | `query_log.py:82` | 1 |
| `pyproject.toml` | MODIFY | `"navigator-auth[otel]>=1.0.0,<2",` | `pyproject.toml:116` | 1 |
| `policies/HARDENING.md` | MODIFY | `La clave no crea sesión. QS evalúa …` (line starts with `La clave no crea sesión.`) | `HARDENING.md:327` | 1 |
| `tests/auth/test_service_apikey.py` | MODIFY | `async def test_key_cannot_dispatch_stored_multi(service: SimpleNamespace) -> None:` | `test_service_apikey.py:121` | 1 |
| `tests/handlers/test_multiquery_stored_preflight.py` | MODIFY | `await handler._authorize_pipeline(request, {"b": {"slug": "secret"}, **_RAW}, {"f": {}}, {})` | `test_multiquery_stored_preflight.py:175` | 1 |
| `policies/apikeys.yaml` | CREATE | — | — | — |
| `tests/multi/test_pipeline_capabilities.py` | CREATE | — | — | — |
| `tests/auth/test_apikey_multiquery.py` | CREATE | — | — | — |

`uv.lock` is regenerated by `uv lock` (Module 4); it has no anchor.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- All-or-nothing preflight before any child starts, as `MultiQS._preflight_principal` and
  `QueryHandler._authorize_pipeline` already do.
- Two decisions per keyed run, and both must allow: owner-only through the principal path
  (`enforce_principal`, which evaluates with `request=None`), and key-aware with the real request
  (`_enforce_pbac`, `guardian.filter_resources(request=request)`). Key evidence is read only from the request, so
  the key decision must never be evaluated through a `QSPrincipal` alone.
- Keep the opt-in marker (`@allow_apikeys()`) and the usage audit. Only `service_query` carries the marker.
- PBAC denials answer 404. Messages to the client never name a policy, a step configuration or the key.
- `self.logger` for logs; no `print`.
- Policy names and YAML keys in English; `policies/HARDENING.md` in Spanish.

### Known Risks / Gotchas
- **Installed navigator-auth is 1.0.0.** It has no credential selectors and sets no key identity evidence, so the
  new tests cannot pass until the shared environment has 1.1.0. `uv pip install --dry-run
  'navigator-auth[otel]==1.1.0'` resolves cleanly (one package replaced). The host operator upgrades the shared
  environment before workers start; worktree agents must not install it themselves (see Worktree Strategy).
- **Evaluation semantics with selectors: verified by run on 2026-12-28** (§8 Q4) against the real evaluator of
  navigator-auth 1.1.0, with `baseline.yaml`, `defaults.yaml` and the §2 policy file loaded. The `enforcing` deny
  at 500 denies the six actions to a key whose owner is in `superuser`; an `enforcing` allow at 600 with `api_keys`
  wins for the named key, slug and action only; `actions: ["*"]` in `baseline.yaml` does match the new action
  names, so without `apikeys.yaml` a key is allowed (the probe then answers 403). A grant is ignored, and the key
  stays denied, when it is not `enforcing`, or when its priority is 500 or lower. The M4 tests keep these as
  regression tests; if the engine ever behaves differently, stop and report; do not weaken the checks.
- **The probe sets `ctx.api_key_identity = (owner_id, NIL_DEVICE)`** on the `EvalContext` built from the real
  request (§8 Q3, verified by run): the evaluator reads the replaced value, and the decision cache is keyed by
  the identity, so the probe and the real decision never share an entry. The feature must not ship without the
  probe: it is what protects a deployment that lacks `apikeys.yaml`.
- **A deployment's own high-priority allow** (an `enforcing` allow above 500 for a group, on `*`) would grant the
  actions to that group's keys. The probe detects it for the calling owner and answers 403.
- **Owner-wide grants are refused by design.** A grant with `user_id` and no `device_id` makes the probe fail.
  HARDENING.md must say so.
- **Rotation**: a rotated key gets a new `device_id` and loses its grants until the policy is updated; the
  rotation grace period covers the change.
- **Residual exposure**: a leaked key still reads every single slug its owner can read. Mitigation: issue report
  keys to a dedicated low-privilege user, never to a personal or superuser account.
- **Identity is forwarded to children for keyed runs only.** Children then enforce `driver:use`,
  `datasource:use` and per-user filters as the owner. A child denied at run time (not in the preflight) fails the
  run after other children may have read data; `Output` runs after all children, so nothing is written.
- **Remote children run without the principal** (`querysource/queries/multi/sources/executors.py:223` logs a
  warning). That is why `slug:multi_remote` is a separate grant.
- **`body_keys` must be captured before `MultiQS` is built**: `MultiQS.__init__` pops `queries`, `files` and
  `sources` from the same dict (`querysource/queries/multi/__init__.py:297-299`).
- **A stored slug with `provider == "multi"` whose `query_raw` is not a pipeline** is wrapped as a single child
  whose alias is the slug; a keyed body for it can then only use that alias. Fail-closed, acceptable.
- **Mocked `backend.authorize` in tests** does not set the identity evidence; see §4 fixtures.
- **`tests/handlers/test_multiquery_stored_preflight.py`** calls `_authorize_pipeline` positionally; Module 2
  changes the argument list, so Module 3's task updates that call.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `navigator-auth[otel]` | `>=1.1.0,<2` (was `>=1.0.0,<2`, `pyproject.toml:116`) | first release with `auth_methods` / `api_keys` subject selectors and verified key identity evidence |

---

## Consequences

- decision audit not configured in this repository

---

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M3 → M1: `_authorize_key` calls `pipeline_capabilities`.
  - M3 → M2: `_authorize_pipeline` receives `sources` from the changed callback.
  - M5 → M3: `_finish` reads `request["qs_capabilities"]`, set by `_authorize_key`.
  - M6 → M3, M4: the guide documents their final behaviour.
  - M1, M2 and M4 have no edge between them and are expected to run concurrently.
- **Shared files**: `querysource/queries/multi/__init__.py` (M1 and M2) — their tasks are serialized.
  `tests/auth/test_service_apikey.py` and `tests/handlers/test_multiquery_stored_preflight.py` belong to M3.
- **Exclusive resources**: `pyproject.toml` + `uv.lock` (M4) — `parallel: false`. The shared environment must have
  navigator-auth 1.1.0 **before** any worker starts: this is a host-operator action in the primary checkout
  (`uv sync` after the bound is raised, or `uv pip install 'navigator-auth[otel]>=1.1.0,<2'`), never a worker
  action. No `.pyx` or Rust source changes, so no extension rebuild.
- **Cross-feature dependencies**: `multiquery-preflight` (merged on `dev`, PR #708). navigator-auth 1.1.0 is
  released on PyPI. Phase 2 depends on navigator-auth work that is not specified yet.

---

## 8. Open Questions

- [x] Where do per-key scopes live? — *Resolved in proposal*: Ambos, por fases: ABAC policies per key in
      QuerySource first, then scopes stored on the key in navigator-auth. *(This spec is Phase 1; Phase 2 is a
      `Deferred:` non-goal.)*
- [x] Does the default deny also apply to single stored queries? — *Resolved in proposal*: Solo a MultiQuery.
      *(New `slug:multi_*` actions; `slug:execute` untouched; AC 11.)*
- [x] What may a keyed MultiQuery contain? — *Resolved in proposal*: Todo con permiso explícito. *(Six capability
      actions, unknown steps refused; AC 4, AC 5.)*
- [x] How are the gaps that also affect sessions handled? — *Resolved in proposal*: Arreglo aparte y antes.
      *(Brief `multiquery-preflight`, merged on `dev`.)*
- [x] Does the prerequisite fix go to `main` as a hotfix or to `dev`? — *Resolved*: the proposal says hotfix to
      `main`; the brief records the later owner decision of 2026-12-28 that the PR targets `dev`, and it was
      merged there (PR #708).
- [x] Q1. Is Phase 2 an amendment of navigator-auth FEAT-144 or a new feature there? — *Resolved by Jesus Lara,
      2026-12-29*: a new feature in navigator-auth, after FEAT-144 lands. FEAT-144 stays as approved.
- [ ] Q2. Which capabilities does `Roadshows_projected_exec` use? — *Owner: tbd*. Its definition was not read; it
      decides the first grant, not the implementation.
- [x] Q3. Can the probe replace `api_key_identity` on an `EvalContext` built from the real request in
      navigator-auth 1.1.0, and does the evaluator then use the replaced value? — *Resolved by run, 2026-12-28*:
      yes. With a pinned grant loaded, the real identity is allowed and the same context with
      `ctx.api_key_identity = (owner_id, "00000000-0000-0000-0000-000000000000")` is denied by
      `apikey_multiquery_default_deny`; a later evaluation of the real identity is still allowed. Run against
      the unpacked 1.1.0 wheel with the `EvalContext(request=…)` and `check_access(…)` calls of
      `querysource/auth/enforcement.py:114` and `:130`.
- [x] Q4. Do the priorities and `enforcing` flags of §2 Data Models give the intended result with credential
      selectors and with `baseline.yaml` loaded? — *Resolved by run, 2026-12-28*: yes (same run as Q3).
      Deny only: the six actions denied, `slug:execute` unaffected, a session unaffected. Pinned grant at 600
      `enforcing`: allowed for that device, slug and action only. Owner-wide grant, no `apikeys.yaml`, or a
      group allow above 500: the probe is allowed, so the request answers 403. Grant not `enforcing`, or at
      priority 500 or 400: denied. Key evidence missing: denied. See §7.
- [x] Q5. Are the action names final? — *Resolved by Jesus Lara, 2026-12-29*: final as written.
- [x] Q6. The proposal's status was `review`. — *Resolved by Jesus Lara, 2026-12-29*: marked `accepted`.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `gpt-5.6-luna` · Status: skipped (exploration doc status is `review`, not `accepted`)
> · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

Expert consult (`parrot sdd experts consult`): 0 contributions (no expert bundle could be loaded).

---

## 10. Documentation

- **Policy**: `none` — this repository has no tech wiki configured (`techwiki: null` in `sdd/config.json`, no
  `wiki/` directory). Operator documentation is delivered by Module 6 in `policies/HARDENING.md`.
- **Pages**: none
- **API modules** (informational — docstring completeness expectation):
  - `querysource.queries.multi` (`pipeline_capabilities`)
  - `querysource.handlers.multi` (`QueryHandler._authorize_key`, `QueryHandler._authorize_pipeline`)

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-28 | Jesus Lara / Claude Code | Initial draft from `sdd/proposals/apikeys-scoped-multiquery.proposal.md` |
| 0.2 | 2026-12-29 | Jesus Lara / Claude Code | §8: Q1, Q5, Q6 resolved by the owner; Q3, Q4 resolved by a run against navigator-auth 1.1.0; §7 updated |
