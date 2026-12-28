---
kind: brief
slug: multiquery-preflight
key: multiquery-preflight
base_branch: main
source:
  type: text
  ref: sdd/state/FEAT-189/findings (F002, F003, F004, F006), on dev
  url: null
jira_issue_key: null
ledger_issue: null
created: '2026-12-28'
---

# Brief: Authorise stored MultiQuery pipelines before running them

> **Public repository.** This branch describes an unfixed vulnerability. Do not push it, or open its PR, until the
> fix is implemented on it and ready to release.

## Problem

An authenticated caller can run stored queries without permission, and can change what a stored query does. Found
while researching FEAT-189 (API keys on MultiQuery). Reproduced in-process on 2026-12-28 with fake policies,
repository and sources; no database, network or production system was used.

| # | Request | Result |
|---|---|---|
| P1 | `/api/v3/queries/{slug}` with a deny-all guardian | MultiQS is reached with zero PBAC checks |
| P2 | body sets `remote` and `worker` on a stored child | the child is dispatched to the caller's host:port |
| P3 | plain slug, body has `slug` and `tenant` | another slug of another tenant is loaded and run |
| P4 | stored raw child, body sets `slug` on it | the raw child is replaced by the caller's slug |
| P5 | plain slug, body has `files` and `sources` | the caller's file path and sources are added to the run |
| P6 | inline pipeline with a raw SQL child | `raw_query:execute` is not checked (read, not run; issue:9c790042315d) |

## Root cause

`QueryHandler.query` builds its preflight from the request body. For a slug request it sets the child and file maps
to empty (`querysource/handlers/multi.py:411`), so nothing is checked, and the stored definition is loaded later
inside `MultiQS.query`, whose own preflight does nothing without a principal
(`querysource/queries/multi/__init__.py:435`). The v3 routes call `QueryHandler.query` directly
(`querysource/services.py:276`), so the parent slug is not checked either; only the tenant dispatcher does that
(`querysource/handlers/tenant.py:200`). Separately, `MultiQS` merges request conditions into child entries without
reserving the keys that define identity and dispatch (`querysource/queries/multi/__init__.py:577` and `:685`), and
its plain-slug branch keeps `files` and `sources` from the body.

## Research findings

- The code is identical on `main` and `dev` for the affected files.
- Not a design decision: the PBAC spec requires an all-or-nothing preflight over slugs, files and raw queries. The one
  documented exception was running a stored write pipeline over HTTP, left open by FEAT-160 for its owner; see Decisions.
- `web.HTTPNotFound` raised inside `qs.query()` would become a 500, because the handler has a broad
  `except Exception` around that call.
- The scheduler builds `MultiQS(slug=...)` with no request; it must keep working unchanged.
- API keys cannot reach these routes; middleware and the tenant dispatcher reject them.
- **Not covered here**: `Table`, `DWHDestination`, `ToS3` and `ToSharepoint` outputs and external `sources` have no
  grant of their own, inline or stored. An inline pipeline may still name its own `worker`. Per-user filters
  (FEAT-184) still get no identity in MultiQuery children. Track these separately.

## Decisions

Answered by Jesus Lara, 2026-12-28:

- A stored pipeline with `TableDelete`, `ExecuteSQL` or hooks requires `datasource:use` on `pg_admin` when run over
  HTTP, as inline pipelines do. This closes the FEAT-160 follow-up.
- issue:9c790042315d is fixed here. The brief is not ledger-sourced, so close that issue by hand after release.

Set by this brief: denials answer 404, as today; a reserved key in request conditions is rejected with
`DriverError`, as hooks already are, and not silently dropped.

## Fix plan

- **HOTFIX-multiquery-preflight-1** — make the stored definition immutable to request input (P2–P5).
- **HOTFIX-multiquery-preflight-2** — authorise the parent slug, then the loaded pipeline, before any child starts (P1, P6, write gate).

Order: 1 then 2; both edit `querysource/queries/multi/__init__.py`.

## Release notes and rollout

Behaviour changes to announce:

- Users without permission on a slug or on one of its children now get 404 on v3 and on tenant routes.
- Stored write pipelines need `datasource:use` on `pg_admin`; inline raw SQL children need `raw_query:execute`.
- A body that sends `tenant`, `slug`, `query`, `driver`, `datasource`, `remote` or `worker` as a condition fails.
  A client using one of these names as a filter must change it.

With `policies/baseline.yaml` loaded, any authenticated user still passes; check the production policies first.
After release, merge `main` back into `dev`.

## Validation commands

The worktree was created without native artifacts. Build the extensions in place before running tests.

- `pytest tests/test_multiqs_reserved_conditions.py -q`
- `pytest tests/handlers/test_multiquery_stored_preflight.py -q`
- `pytest tests/test_multiqs_source_hooks.py tests/test_multiqs_remote_dispatch.py tests/test_multiquery_hooks_gate_http.py tests/test_multiquery_write_gate_http.py -q`
- `pytest tests/handlers/test_multiquery_pbac_smoke.py tests/multi/test_multiqs_principal.py tests/auth/test_service_apikey.py tests/tenants/test_tenant_policy_preflight.py -q`
