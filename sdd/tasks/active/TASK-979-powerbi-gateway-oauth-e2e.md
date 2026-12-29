# TASK-979: Develop the Power BI gateway OAuth connector and end-to-end test

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L (4–8h of engineering, excluding deployment and scheduled refresh waits)
**Depends-on**: TASK-992 (deployed OData routes, for the live validation)
**Assigned-to**: unassigned

## Context

Module 12 serves customers signing in through navigator-auth. Prove that the packaged Power Query
connector reads only the consenting user's data, renews access through a customer gateway and stops
refreshing after revocation. This task covers the Navigator OAuth part of AC13–AC15 and Spike 4.

This is the first indexed task for FEAT-188. Connector and fixture development can start independently.
The live test needs the deployed M9/M10 routes, NA-5 user authentication, a registered public client
and an isolated test tenant with a gateway administrator. No task IDs exist for those modules yet.
When they are indexed, link the server prerequisite before scheduling integrated validation.
Missing prerequisites leave live acceptance pending. Do not mark the whole feature complete.

## Scope

- Implement the OAuth Power Query extension, reproducible package build and gateway setup in M12.
- Develop an opt-in end-to-end pytest that drives the actual extension with PQTest, plus offline
  tests of the result checks. Use the same package and fixture for the Power BI Service trial.
- Keep the registered callback, scopes and HTTPS endpoints consistent across Desktop and gateway.
  Use an isolated test grant. Keep user credentials, codes, tokens and PKCE verifiers out of outputs.

**Out of scope** — implementing the OData server, changing navigator-auth, deploying a production
gateway, and qualifying Basic or Microsoft Entra sign-in.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `connectors/powerbi/QuerySource.pq` | CREATE | Power Query data source, OAuth callbacks and gateway connection check |
| `tests/e2e/test_powerbi_gateway_oauth.py` | CREATE | Offline checks and gated end-to-end run using the packaged extension |
| `connectors/powerbi/README.md` | CREATE | Build, consent, test setup, scheduled refresh, evidence and teardown |

## Codebase Contract (Anti-Hallucination)

Verified at `d53709fd`. The client consumes an external HTTP contract and has no QuerySource runtime imports.

### Verified Imports

```python
import asyncio  # tests/test_query_log.py:3
import os  # tests/unit/test_udf_keyword_resolution.py:2
from pathlib import Path  # tests/qsurl/test_docs.py:5

import pytest  # tests/e2e/test_qs_dry_run.py:14
```

### Existing Signatures to Use

- The spec defines NA-5 at line 173, the M12 interface at lines 652–670 and the live gate in
  §5 AC13–AC15 and §8 Spike 4. Use the public service root, metadata and entity collection routes.
- OAuth contract of navigator-auth, verified by the orchestrator on 2026-12-29 against its
  `documentation/oauth.md` at `f2ebe33`. Use these facts; do not look for another checkout or revision:
  `GET /oauth2/authorize` with `response_type=code`, `client_id`, `redirect_uri`, `scope`, `state`,
  `code_challenge`, `code_challenge_method=S256` (`plain` is rejected; PKCE is required for public clients).
  `POST /oauth2/token`, form-encoded: `grant_type=authorization_code`, `code`, `client_id`, `redirect_uri`,
  `code_verifier`; the response has `access_token`, `token_type`, `expires_in`, `refresh_token`, `scope`.
  Refresh: `grant_type=refresh_token`, `refresh_token`, `client_id` (no secret for a public client). It returns a
  new access token AND a new refresh token; the old one is revoked at once and reusing it revokes the whole chain
  with `invalid_grant`. A refresh token is issued only when `offline_access` was requested.
  `POST /oauth2/revoke` takes `token`, `token_type_hint`, `client_id` and always answers 200.
  Access tokens live 3600 s by default. Check the deployed issuer before registering the client.
- Use Microsoft's [OAuth callback signatures](https://learn.microsoft.com/en-us/power-query/handling-authentication),
  [URI parameter contract](https://learn.microsoft.com/en-us/power-query/handling-resource-path),
  [TestConnection contract](https://learn.microsoft.com/en-us/power-query/handling-gateway-support),
  [PQTest commands](https://learn.microsoft.com/en-us/power-query/sdk-tools/pqtest-commands-options)
  and [credential setup](https://learn.microsoft.com/en-us/power-query/sdk-tools/pqtest-credentials).
- `pyproject.toml:240–247` enables strict markers. Use an environment gate and existing pytest-asyncio.
  The in-process dry-run fixtures in `tests/e2e/conftest.py:94–115` do not provision a remote service.

### Does NOT Exist

- No connector, packaged extension, Power Query runner fixture or deployed test identity is supplied.
- The OData handler and routes now exist in this branch (`querysource/handlers/odata.py`), but no deployed
  test service exists. Do not simulate successful Service refresh
  with a Python client, mocked bearer, source-text check or dry-run fixture.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "connectors/powerbi/QuerySource.pq", "action": "CREATE"},
    {"path": "tests/e2e/test_powerbi_gateway_oauth.py", "action": "CREATE"},
    {"path": "connectors/powerbi/README.md", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Register a test public client with the exact callback and approved delegated scopes so the test
   exercises user consent. Bind the issuer and allowed service origin to the test deployment.
2. Build the extension first so PQTest and the gateway can exercise the same versioned package.
3. Seed a disposable dataset before opening Desktop. Use a page size of two, tied ordering values,
   three in-range visible IDs, an upper-bound row and a row belonging to another user. This detects
   skipped pages, duplicate rows, missing filtering and identity leakage.
4. Exercise connection, import and successive renewals before revoking the isolated grant.
   Record the Service refresh history separately because PQTest executes locally.
5. Clean up the disposable grant, model and test credentials to keep the run repeatable.

### `connectors/powerbi/QuerySource.pq` (CREATE)

```powerquery
section QuerySource;

[DataSource.Kind="QuerySource", Publish="QuerySource.Publish"]
shared QuerySource.Contents = Value.ReplaceType(
    Contents, type function (serviceRoot as Uri.Type) as table
);

Contents = (serviceRoot as text) as table =>
    // FILL IN: enforce the configured HTTPS origin and service path before using OData.Feed.
    ...;

StartLogin = (dataSourcePath, state, display) =>
    // FILL IN: S256 challenge, callback, state, offline_access and single-login context.
    ...;
FinishLogin = (context, callbackUri, state) =>
    // FILL IN: reject errors and state mismatch before exchanging the code with its verifier.
    ...;
Refresh = (dataSourcePath, refreshToken) =>
    // FILL IN: return both new tokens, propagate invalid_grant and require renewed consent.
    ...;
TestConnection = (dataSourcePath as text) as list =>
    {"QuerySource.Contents", dataSourcePath};

QuerySource = [
    TestConnection = TestConnection,
    Authentication = [OAuth = [
        StartLogin = StartLogin, FinishLogin = FinishLogin, Refresh = Refresh
    ]],
    Label = "QuerySource"
];
QuerySource.Publish = [
    // FILL IN: register the connector for Desktop with a descriptive label and category.
    ...
];
```

**Why** — The same URI-typed entry point anchors the credential and gateway connection check.
Use a trusted issuer for token requests and the SDK credential mechanism for the data feed.
Never send a bearer to an arbitrary root. Force connection failures to propagate.

### `tests/e2e/test_powerbi_gateway_oauth.py` (CREATE)

```python
"""Exercise the packaged QuerySource extension with a dedicated OAuth test grant."""
import asyncio
import os
from pathlib import Path

import pytest


def assert_visible_ids(actual: list[int], expected: list[int]) -> None:
    """Check exact ordered results, including duplicates and unexpected identities."""
    # FILL IN: compare ordered sequences against the seeded fixture without printing rows.


def test_gateway_result_checks() -> None:
    """Exercise the oracle offline with valid, missing, repeated and unauthorized IDs."""
    # FILL IN: include negative cases that must raise even when the row count matches.


async def run_pqtest(executable: Path, package: Path, query: Path, command: str) -> bytes:
    """Execute a bounded SDK check and report sanitized failures."""
    # FILL IN: use asyncio.create_subprocess_exec, -e and -q, timeout and process cleanup.


@pytest.mark.asyncio
async def test_powerbi_gateway_oauth(tmp_path: Path) -> None:
    """Check the real connector against a deployed service at the selected lifecycle stage."""
    # FILL IN: gate on QS_POWERBI_E2E, validate required inputs and drive the SDK as specified below.
```

**Why** — Default runs must work without Power BI. Only the live case may skip when the flag is
absent. With the flag enabled, missing tools, configuration or consent must fail explicitly.
A successful process exit by itself cannot establish a correct result.

### `connectors/powerbi/README.md` (CREATE)

```markdown
# QuerySource OAuth for Power BI
## Build and install
<!-- FILL IN: exact SDK version and commands, callback, compatible gateway and package digest. -->
## Prepare the isolated test
<!-- FILL IN: public client, fixture rows, delegated consent, PQTest credential setup and inputs. -->
## Run the lifecycle
<!-- FILL IN: Desktop, SDK stages, gateway admin, schedule, expiry, revocation and cleanup. -->
## Evidence
<!-- FILL IN: dated redacted observations for each stage, including failures and blocked checks. -->
```

**Why** — An operator must be able to reproduce the same test and distinguish gateway evidence
from local results without receiving another user's credentials.

### FILL IN checklist

- [ ] Complete the public-client callbacks and reject invalid state before calling the token endpoint.
- [ ] Document package construction and load the resulting extension on both test hosts.
- [ ] Implement the offline result oracle, stage-specific checks, timeouts and sanitized diagnostics.
- [ ] Record separate SDK and scheduled-refresh outcomes, prerequisites and teardown.

## Repository layout (orchestrator note)

QuerySource is a single package at `querysource/` with tests in `tests/`. The `packages/<dist>/` layout in
`AGENTS.md` belongs to another project (issue:165d26edfe5e); `.claude/rules/codebase-conventions.md` applies.
Do not stop for that difference.

---

## Acceptance Criteria

- [ ] Build a loadable `.mez` without a client secret. A cancelled or mismatched callback fails
  safely. A valid grant authenticates the consenting Navigator user with no ambient cookie.
- [ ] Offline tests run without network access and catch a missing, repeated or out-of-scope ID.
- [ ] Live SDK connection and import use the built package and return the exact ordered visible IDs
  across at least two pages. Confirm metadata visibility and both folded range bounds.
- [ ] Demonstrate two successful renewals using rotated credentials without a new interactive login.
  After revocation, the next renewal fails for the expected authorization reason.
- [ ] The customer test gateway validates the same package. Verify Desktop import, on-demand refresh
  and scheduled refresh after expiry. Retain sanitized evidence and remove disposable test resources.
- [ ] Run Ruff on the new Python test. Report unexecuted live checks as pending. Never count a skip
  as successful acceptance of Spike 4.

## Validation Commands

- `pytest tests/e2e/test_powerbi_gateway_oauth.py -q`

## Test Specification

Run the command offline first. For live validation repeat it with `QS_POWERBI_E2E=1` and supply the SDK path,
package path, approved service root and lifecycle stage via environment. Configure delegated consent
in the SDK's protected credential store. Never pass tokens via command arguments. Generate a temporary
M query calling the shared entry point and projecting only fixture IDs. Use deterministic fixture data.

| Stage | Required observation |
|---|---|
| Initial | PQTest `test-connection` and `run-test` succeed. The authorized set is visible, the forbidden set absent and all three expected rows arrive in order. |
| Renew | Repeat after each of two short test access-token lifetimes without resetting credentials. Check fresh server requests and successful renewals to exclude cached reads. |
| Gateway | Install the same build on the test gateway and configure OAuth as gateway administrator. Confirm a fresh scheduled read after expiry from refresh history and sanitized service events. |
| Revoked | Revoke only the disposable grant. Trigger renewal after expiry. Assert an authorization failure, with no silent cookie fallback or successful data read. A timeout or unrelated connection error fails the test. |

## Agent Instructions

Work in the FEAT-188 feature worktree. Recheck the active index and prerequisites before execution.
Limit edits to the three paths above. Preserve the test grant and model identifiers only in the
isolated environment. Use the repository's SDD finalization process with actual validation evidence.

## Completion Note

Pending implementation and verification.
