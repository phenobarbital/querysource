# TASK-988: OData credentials binding and Power BI challenge

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-980, TASK-981, TASK-982
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 and review findings R1, R4. Emits the `401` challenge that makes Power BI start "Organizational account" sign-in, rejects `?apikey=` before anything else, and turns the request state left by navigator-auth into the session QuerySource reads. Before starting, read "Decision for Module 7" in `sdd/state/FEAT-188/spike-results.md` (AC16). The Basic and Entra transports depend on navigator-auth FEAT-144, which is not released: bind them by name only if the installed package exports them, otherwise fail closed.

---

## Scope

- Implement `challenge_headers`, `has_credentials`, `odata_challenge_middleware` and `bind_identity` with the spec signatures, plus the model `ODataIdentity`.
- Reject any `apikey` query parameter under the prefix with `403` before challenge or authentication, for every method.
- Normalise refusals: OData error envelope and `OData-Version` header on every `401`/`403` under the prefix, raised or returned; put the challenge header on every `401`.
- Capability detection for the companion: `allow_basic_apikeys`, `allow_entra_bearer` (`navigator_auth.decorators`) and `AUTH_MECHANISM_ENTRA` (`navigator_auth.conf`) imported in `try/except ImportError`; expose `BASIC_KEYS_AVAILABLE` and `ENTRA_AVAILABLE` and a helper `opt_in(handler)` that applies the available markers.
- Tests in `tests/auth/test_odata_credentials.py`: `test_challenge_no_credentials`, `test_bind_identity_apikey`, `test_odata_url_key_rejected` (unit level), `test_odata_transport_opt_in`, and gated `test_odata_basic_key` / `test_odata_entra_bearer` / `test_odata_entra_subject` / `test_odata_oauth_user` that skip only when the companion capability is absent.

**NOT in scope**: registering the middleware (TASK-992), verifying tokens or keys (navigator-auth does), the handlers (TASK-991).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/credentials.py` | CREATE | Challenge middleware and identity binding |
| `tests/auth/test_odata_credentials.py` | CREATE | Unit and gated companion tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from aiohttp import web
from pydantic import BaseModel
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT   # verified: querysource/handlers/tenant.py:12
from navigator_auth.decorators import allow_apikeys                                              # verified: querysource/handlers/tenant.py:13
from querysource import conf                          # ODATA_AUTHORIZATION_URI added by TASK-982
from querysource.odata.errors import ODataError       # created by TASK-981
```

### Existing Signatures to Use
```python
# querysource/handlers/tenant.py:276-305 — the pattern bind_identity mirrors for a key
@allow_apikeys()
async def service_query(self, request):
    # request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY ; request["userdata"] ; request.get("authenticated") is True  (279-292)
    # request["user_session"] = {"user_id", "username", "userinfo": claims, AUTH_SESSION_OBJECT: claims}                     (299-304)

# navigator-auth request state (installed 1.0.0; ../navigator-auth 1.1.0)
# conf.py:116-119  AUTH_MECHANISM_KEY = "auth_mechanism"; AUTH_MECHANISM_BEARER = "bearer"; AUTH_MECHANISM_APIKEY = "apikey"; AUTH_MECHANISM_COOKIE = "cookie"
# auth.py:2198-2217 AuthHandler.auth_middleware adds its own bearer challenge to a 401 only when WWW-Authenticate is absent

# Companion navigator-auth FEAT-144 (DRAFT, not released — names proposed in
# ../navigator-auth/sdd/specs/entra-resource-bearer-apikey-rotation.spec.md):
#   navigator_auth.decorators.allow_basic_apikeys, allow_entra_bearer ; navigator_auth.conf.AUTH_MECHANISM_ENTRA = "entra"
#   request["entra_claims"] = {tid, oid, scp, appid, preferred_username}

# querysource/queries/query_log.py:107-111 — the existing key gate (reference for header validation rules)
```

### Does NOT Exist
- ~~`allow_basic_apikeys`, `allow_entra_bearer`, `AUTH_MECHANISM_ENTRA` in the installed navigator-auth~~ — not exported by 1.0.0 or 1.1.0; import them only inside `try/except ImportError`
- ~~`WWW-Authenticate` emitted by QuerySource~~ — none today
- ~~token or key verification in QuerySource~~ — navigator-auth verifies; this module only reads the resulting request state
- ~~a cookie fallback when an explicit credential fails~~ — forbidden by the spec

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/odata/credentials.py",
      "action": "CREATE"
    },
    {
      "path": "tests/auth/test_odata_credentials.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/handlers/tenant.py#TenantQueryHandler.service_query"
  ]
}
```

---

## Implementation Notes

- The middleware matches only `/odata` and paths starting with `/odata/`; every other path passes straight through.
- Never log the `apikey` value, the Authorization header or a token.
- A keyed request needs PBAC enabled (`app["security"]` and `app["policy_evaluator"]`), as in `service_query`; otherwise `403`.
- An Entra caller is identified by the verified pair `(tid, oid)` from the companion's claims; the UPN is display only (R1).
- A returned (not raised) `401` response must be converted too.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Read the spike decision — *why*: it says which transports are supported and with which `authorization_uri`.
2. Write the capability detection and `opt_in` — *why*: the handler task applies it without knowing whether the companion is installed.
3. Write the middleware in this order: prefix check, URL key rejection, credential presence, downstream call, refusal normalisation — *why*: R4 requires the key rejection before authentication.
4. Write `bind_identity` mirroring `tenant.py:279-304`.

### `querysource/odata/credentials.py` (CREATE)
```python
"""Power BI challenge and credential binding for the OData routes."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from aiohttp import web
from navigator_auth.conf import AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_auth.decorators import allow_apikeys
from pydantic import BaseModel

from .. import conf
from .errors import ODataError

try:  # navigator-auth FEAT-144 (coordinated release); absent on older versions.
    from navigator_auth.decorators import allow_basic_apikeys
    BASIC_KEYS_AVAILABLE = True
except ImportError:
    allow_basic_apikeys = None
    BASIC_KEYS_AVAILABLE = False
try:
    from navigator_auth.conf import AUTH_MECHANISM_ENTRA
    from navigator_auth.decorators import allow_entra_bearer
    ENTRA_AVAILABLE = True
except ImportError:
    AUTH_MECHANISM_ENTRA = None
    allow_entra_bearer = None
    ENTRA_AVAILABLE = False

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
ODATA_PREFIX: str = "/odata"
logger = logging.getLogger(__name__)


class ODataIdentity(BaseModel, frozen=True):
    """Verified caller of an OData request."""
    mechanism: str
    user_id: int | str
    claims: Mapping[str, Any]


def opt_in(handler: Any) -> Any:
    """Mark a handler for header keys and for every companion transport that is installed."""
    handler = allow_apikeys(handler)
    # FILL IN: apply allow_basic_apikeys / allow_entra_bearer when available — never define the
    # attributes by hand when the companion is absent (fail closed).
    return handler


def is_odata_path(path: str) -> bool:
    """True for /odata and for paths starting with /odata/."""
    return path == ODATA_PREFIX or path.startswith(ODATA_PREFIX + "/")


def challenge_headers() -> dict[str, str]:
    """{"WWW-Authenticate": 'Bearer authorization_uri="..."'} from ODATA_AUTHORIZATION_URI."""
    return {"WWW-Authenticate": f'Bearer authorization_uri="{conf.ODATA_AUTHORIZATION_URI}"'}


def has_credentials(request: web.Request) -> bool:
    """False when the request carries nothing navigator-auth could authenticate."""
    # FILL IN: X-API-KEY present, session cookie present, or Authorization with a non-empty value
    # after the scheme ("Bearer " alone is empty) — bounded by test_challenge_no_credentials.
    raise NotImplementedError


@web.middleware
async def odata_challenge_middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
    """Inside audit and before auth: reject URL keys, issue challenges and normalise refusals."""
    if not is_odata_path(request.path):
        return await handler(request)
    # FILL IN: (1) any "apikey" query parameter -> 403 OData body; (2) duplicate or blank X-API-KEY ->
    # 401 with challenge; (3) not has_credentials -> 401 with challenge; (4) await handler; convert a
    # raised or returned 401/403 into the OData envelope, adding the challenge to every 401 and
    # replacing an existing WWW-Authenticate — bounded by AC7, AC8, R4.
    raise NotImplementedError


def bind_identity(request: web.Request) -> ODataIdentity:
    """Read the verified request state and seed request["user_session"] for key and Entra mechanisms.

    Raises:
        web.HTTPUnauthorized: No verified mechanism, missing claims or unlinked Entra subject.
        web.HTTPForbidden: A keyed request while PBAC is disabled.
    """
    # FILL IN: mirror querysource/handlers/tenant.py:279-304 for AUTH_MECHANISM_APIKEY; for
    # AUTH_MECHANISM_ENTRA require request["entra_claims"] tid and oid; for bearer/cookie leave the
    # existing session lookup alone and return the token owner — bounded by AC13, R1.
    raise NotImplementedError
```
**Why**: Signatures are the spec skeleton. The optional imports are the only place that names the companion API, so a rename in FEAT-144 touches one file. `opt_in` never fabricates a marker: without the companion the transport stays closed.

### FILL IN checklist
- [ ] `opt_in` — apply available markers
- [ ] `has_credentials`
- [ ] `odata_challenge_middleware` — the four ordered steps
- [ ] `bind_identity` — key, Entra, bearer/cookie branches
- [ ] tests — unit cases with simulated request state, gated companion cases

---

## Acceptance Criteria

- [ ] A request with no credentials or an empty bearer under `/odata` gets `401` with `WWW-Authenticate: Bearer authorization_uri="…"` and an OData error body.
- [ ] `?apikey=` (also blank or repeated, also with a valid cookie, header or bearer) gets `403` before the downstream handler runs.
- [ ] A downstream `401`, raised or returned, leaves with the challenge header replacing navigator-auth's; other statuses keep their code.
- [ ] `bind_identity` seeds `request["user_session"]` exactly as `service_query` for a key; PBAC disabled → `403`.
- [ ] Without the companion, `BASIC_KEYS_AVAILABLE` and `ENTRA_AVAILABLE` are false, `opt_in` sets only `__allow_apikeys__`, and header keys and Navigator bearers still work.
- [ ] Paths outside the prefix are untouched.
- [ ] No secret appears in logs (caplog assertion).
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/auth/test_odata_credentials.py -q`

---

## Test Specification

```python
# tests/auth/test_odata_credentials.py
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from querysource.odata import credentials

async def _ok(request):
    return web.Response(text="ok")

async def test_challenge_no_credentials(monkeypatch):
    monkeypatch.setattr(credentials.conf, "ODATA_AUTHORIZATION_URI", "https://login.microsoftonline.com/t/oauth2/authorize")
    for headers in ({}, {"Authorization": "Bearer "}):
        response = await credentials.odata_challenge_middleware(make_mocked_request("GET", "/odata/", headers=headers), _ok)
        assert response.status == 401
        assert "authorization_uri=" in response.headers["WWW-Authenticate"]
        assert response.headers["OData-Version"] == "4.0"

# also: test_odata_url_key_rejected, test_non_odata_path_untouched, test_downstream_401_gets_challenge (raised and returned),
# test_bind_identity_apikey (+ PBAC disabled -> 403), test_odata_transport_opt_in,
# companion-gated: test_odata_basic_key, test_odata_entra_bearer, test_odata_entra_subject, test_odata_oauth_user
#   (pytest.mark.skipif(not credentials.BASIC_KEYS_AVAILABLE / ENTRA_AVAILABLE, reason="navigator-auth FEAT-144 not installed"))
```
The middleware may raise instead of returning; adapt the first test to whichever the implementation does, but test both the raised and the returned downstream 401.

---

## Agent Instructions

1. Work in the FEAT-188 feature worktree
   (`parrot sdd worktree ensure --slug querysource-powerbi --feature-id FEAT-188`), never on `dev`.
2. Read the spec section named in Context. Check every `Depends-on` task is `done` in
   `sdd/tasks/index/querysource-powerbi.json`.
3. Re-verify the Codebase Contract before writing code; if something moved, fix the contract first.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands.
5. Stage only the files this task lists. Close with
   `parrot sdd task close TASK-988 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-988
- Feature: querysource-powerbi
- Implementation SHA: aea851f90dcdde2fc693f507550dba0a2078b913
- Closed at (UTC): 2026-12-29T17:22:27+00:00
- Fix commits: 57bd6e26e9dc532c6146eb45bb03ee10058ed9fc

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| merge_tier | 246 passed, only the 2 failures and 8 errors of issue:3b86ce370b7e |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 248s · Tokens: n/a |
