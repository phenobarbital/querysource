# TASK-980: Power BI spike endpoint and results record

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h of engineering; the Power BI trials are run by the owner)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 0 and §8 "Live validation for AC15". The owner decided that spikes 1–3 run first. This task builds a throwaway OData endpoint with synthetic rows so a real Power BI can answer: (1) does Basic with a key refresh, with and without a gateway; (2) does same-tenant Organizational account sign in and refresh; (3) which `$filter` text does incremental refresh send. TASK-988 (credentials) and TASK-985 (parser date rewrite) wait for the recorded results (AC16).

---

## Scope

- Implement `scripts/odata_spike/server.py`: a standalone `aiohttp` app exposing `GET /odata/`, `GET /odata/$metadata` and `GET /odata/Events`.
- `Events` has `id` (`Edm.Int64`, key), `created_at` (`Edm.DateTimeOffset`), `created_at_date` (`Edm.Date`) and `amount` (`Edm.Decimal`); 12 synthetic rows across 4 days, served in two pages with `@odata.nextLink`.
- Accept `Authorization: Basic` whose password equals `ODATA_SPIKE_KEY`; answer a missing header or an empty bearer with `401` and `WWW-Authenticate: Bearer authorization_uri="<ODATA_SPIKE_AUTHORIZATION_URI>"`; accept any non-empty bearer and log only its unverified claims `aud`, `tid`, `scp`, `appid`.
- Log, per request, the path and the decoded `$`-prefixed query options. Never log the key, the Authorization header or a token.
- Apply `$filter` only for the two shapes needed to observe folding (`ge`/`lt` on `created_at_date` or `created_at`); any other filter is logged and ignored.
- Write `scripts/odata_spike/README.md` (deploy, Entra registration, the three trials) and the empty results table `sdd/state/FEAT-188/spike-results.md`.
- Unit-test the server with `aiohttp` test utilities.

**NOT in scope**: any `querysource` import, registration in `QuerySource.setup`, token verification, real data, spike 4 (TASK-979). Running the trials and filling the results is the owner's action; the task is done when the endpoint, the README and the empty table exist and the tests pass.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/odata_spike/server.py` | CREATE | Standalone spike endpoint |
| `scripts/odata_spike/README.md` | CREATE | Deploy and trial procedure |
| `sdd/state/FEAT-188/spike-results.md` | CREATE | Results table, filled by the owner |
| `tests/test_odata_spike.py` | CREATE | Tests loading the script by path |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
import base64, json, logging, os          # standard library
from aiohttp import web                    # verified: querysource/queries/query_log.py:13
from lxml import etree                     # dependency: pyproject.toml "lxml>=5.3.0"
import importlib.util                      # tests: load scripts/odata_spike/server.py by path
import pytest                              # verified: tests/e2e/test_qs_dry_run.py:14
```

### Existing Signatures to Use
```python
# No QuerySource symbol is used. pytest runs with asyncio_mode = auto (pytest.ini): async tests need no marker.
# aiohttp test client: the `aiohttp_client` fixture comes from pytest-aiohttp
#   (unverified — check before use: grep -rn "aiohttp_client" tests | head). If absent, use
#   aiohttp.test_utils.TestClient / TestServer directly.
```

### Does NOT Exist
- ~~`scripts/odata_spike/`~~ — created here
- ~~a `scripts` Python package~~ — `scripts/` has no `__init__.py`; the test loads the module with `importlib.util.spec_from_file_location`
- ~~JWT verification in the spike~~ — claims are decoded without verification and only logged

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "scripts/odata_spike/server.py",
      "action": "CREATE"
    },
    {
      "path": "scripts/odata_spike/README.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/state/FEAT-188/spike-results.md",
      "action": "CREATE"
    },
    {
      "path": "tests/test_odata_spike.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- No blocking calls; handlers are `async def`.
- Logging through `logging.getLogger("odata_spike")`, never `print`.
- Secrets only from environment variables: `ODATA_SPIKE_KEY`, `ODATA_SPIKE_BASE_URL`, `ODATA_SPIKE_AUTHORIZATION_URI`. Refuse to start when any is missing.
- Links are built from `ODATA_SPIKE_BASE_URL`, never from the request Host.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Write `server.py` from the block — *why*: the three trials need exactly these behaviours and nothing else.
2. Write the README and the results table — *why*: AC16 is satisfied by the recorded results, which need a fixed shape.
3. Write the tests — *why*: the endpoint must be correct before the owner spends a Power BI session on it.

### `scripts/odata_spike/server.py` (CREATE)
```python
"""Throwaway OData v4 endpoint for the FEAT-188 Power BI spikes. Synthetic data only."""
from __future__ import annotations

import base64
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from aiohttp import web
from lxml import etree

logger = logging.getLogger("odata_spike")
PAGE_SIZE = 6
ODATA_JSON = "application/json;odata.metadata=minimal;charset=utf-8"


def settings() -> dict[str, str]:
    """Return the three required settings; raise RuntimeError naming a missing one."""
    # FILL IN: read ODATA_SPIKE_KEY, ODATA_SPIKE_BASE_URL (strip one trailing "/"),
    # ODATA_SPIKE_AUTHORIZATION_URI from os.environ — bounded by Scope: refuse to start when missing.
    raise NotImplementedError


def rows() -> list[dict]:
    """12 rows: id 1..12, created_at every 8 hours from 2026-01-01T00:00:00Z, amount Decimal-like."""
    # FILL IN: build the list; created_at as ISO text with "Z", created_at_date as YYYY-MM-DD.
    raise NotImplementedError


def unverified_claims(token: str) -> dict:
    """Decode the JWT payload WITHOUT verifying; return only aud, tid, scp, appid ({} on any error)."""
    # FILL IN: base64url-decode the middle segment — never log or return anything else.
    raise NotImplementedError


@web.middleware
async def credentials(request: web.Request, handler):
    """401 + challenge without credentials; accept Basic password == key or any non-empty bearer."""
    # FILL IN: implement the three cases of Scope; log mechanism name and claims only.
    raise NotImplementedError


async def service_document(request: web.Request) -> web.Response: ...
async def metadata(request: web.Request) -> web.Response: ...
async def events(request: web.Request) -> web.Response:
    """One page of Events; logs the $-options; honours $skiptoken (an integer offset)."""
    # FILL IN: filter (two supported shapes), page, add @odata.nextLink while rows remain.
    raise NotImplementedError


def build_app() -> web.Application:
    """Application with the middleware and the three GET routes."""
    # FILL IN: register /odata, /odata/, /odata/$metadata, /odata/Events.
    raise NotImplementedError


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(build_app(), port=int(os.environ.get("PORT", "8080")))
```
**Why**: One file, no QuerySource imports, so it can be deployed alone and deleted later. The function names are what the test loads.

### `sdd/state/FEAT-188/spike-results.md` (CREATE)
```markdown
# FEAT-188 spike results

Endpoint: scripts/odata_spike/server.py — Power BI Desktop version: — Date:

| Spike | Client | Gateway | Result (pass / fail / not offered) | Evidence (redacted) |
|---|---|---|---|---|
| 1 Basic key | Desktop | n/a | | |
| 1 Basic key | Service on-demand | with gateway | | |
| 1 Basic key | Service scheduled | with gateway | | |
| 1 Basic key | Service scheduled | without gateway | | |
| 2 Organizational account | Desktop | n/a | | |
| 2 Organizational account | Service scheduled | per result of row above | | |
| 3 Folding on created_at_date | Desktop incremental policy | n/a | | exact $filter text: |
| 3 Folding on created_at | Desktop incremental policy | n/a | | exact $filter text: |

authorization_uri used:
Decision for Module 2 (keep the _date rewrite / filter the physical timestamp):
Decision for Module 7 (transports to support):
```
**Why**: AC16 needs one fixed record that TASK-985 and TASK-988 read before starting.

### `scripts/odata_spike/README.md` (CREATE)
```markdown
# OData spike for Power BI (FEAT-188, Module 0)
## Run
<!-- FILL IN: the three environment variables, the start command, the HTTPS requirement. -->
## Entra registration
<!-- FILL IN: single-tenant app, Application ID URI = origin of the base URL, scope user_impersonation,
     pre-authorised client ids from spec §2/§7. -->
## Trials
<!-- FILL IN: step-by-step for spikes 1, 2 and 3 and where to write each result. -->
## Teardown
<!-- FILL IN: remove the deployment and the test key. -->
```
**Why**: The owner runs the trials from this page alone.

### FILL IN checklist
- [ ] `server.py::settings`, `rows`, `unverified_claims` — as documented in each docstring
- [ ] `server.py::credentials` — three cases; never log secrets
- [ ] `server.py::events` — two filter shapes, two pages, nextLink from the configured base URL
- [ ] `README.md` — four sections
- [ ] tests — bodies of the cases listed in Test Specification

---

## Acceptance Criteria

- [ ] `GET /odata/$metadata` parses as CSDL with a key on `Events` and both date properties.
- [ ] No credentials and an empty bearer → `401` with the `authorization_uri` challenge; correct Basic password → `200`; wrong password → `401`.
- [ ] Two pages return the 12 rows once; the next link starts with the configured base URL.
- [ ] The log contains the `$filter` text and never the key or a token.
- [ ] `sdd/state/FEAT-188/spike-results.md` exists with the empty table.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/test_odata_spike.py -q`

---

## Test Specification

```python
# tests/test_odata_spike.py
import importlib.util
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1] / "scripts" / "odata_spike" / "server.py"


@pytest.fixture
def spike(monkeypatch):
    monkeypatch.setenv("ODATA_SPIKE_KEY", "test-key")
    monkeypatch.setenv("ODATA_SPIKE_BASE_URL", "https://spike.example.test/odata")
    monkeypatch.setenv("ODATA_SPIKE_AUTHORIZATION_URI", "https://login.microsoftonline.com/t/oauth2/authorize")
    spec = importlib.util.spec_from_file_location("odata_spike_server", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

# cases: test_challenge_without_credentials, test_empty_bearer_challenged, test_basic_key_accepted,
# test_wrong_basic_rejected, test_metadata_is_csdl, test_two_pages_cover_all_rows,
# test_date_filter_applied, test_log_has_filter_not_secret (caplog)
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
   `parrot sdd task close TASK-980 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-980
- Feature: querysource-powerbi
- Implementation SHA: 295ed96a003a3402bf24b7b8e64b12cfe43a465d
- Closed at (UTC): 2026-12-29T12:58:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | red on tests/auth/test_service_apikey.py and tests/test_query_log.py, files this feature does not touch (issue:3b86ce370b7e); task tier 17 passed |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 293s · Tokens: n/a |
