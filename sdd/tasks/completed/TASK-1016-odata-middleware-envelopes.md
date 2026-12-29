# TASK-1016: OData envelopes for middleware failures and one session seeder

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-993
**Assigned-to**: unassigned
**Discovered-from**: `issue:3b8c99eaa7c7`

---

## Context

Points 2 and 4 (session half) of `issue:3b8c99eaa7c7`. `odata_challenge_middleware` normalises only 401 and 403. A
router 404/405, a 503 or a 400 raised under `/odata` leaves without the OData envelope or `OData-Version`, against AC3.
The request-local session built for a verified key is also written out three times: twice in
`odata/credentials.py`, once in `handlers/tenant.py`.

## Scope

- Answer every raised or returned HTTP error (status >= 400) under `/odata` with an OData envelope, keeping its status.
- Leave a response that already carries `OData-Version` untouched, except the existing 401/403 handling.
- Keep `Allow` (405) and `Retry-After` (503); send no other downstream header and no downstream text.
- Extract the session mapping to one function and use it in the three places.

**NOT in scope**: `ODataService._fail` (TASK-1017), redirects (3xx), non-HTTP exceptions, any change to who is authenticated,
the validation around the mapping in `tenant.py` and `bind_identity`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/odata/errors.py` | MODIFY | kinds `method_not_allowed` and `unavailable` |
| `querysource/odata/credentials.py` | MODIFY | middleware envelopes; use the seeder |
| `querysource/auth/request_gate.py` | MODIFY | `seed_user_session` |
| `querysource/handlers/tenant.py` | MODIFY | use the seeder |
| `docs/ODATA.md` | MODIFY | two rows of the error table |
| `tests/auth/test_odata_credentials.py` | MODIFY | envelope tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from ..auth.request_gate import seed_user_session            # NEW, created here (credentials.py)
from querysource.auth.request_gate import seed_user_session  # NEW (tenant.py uses absolute imports)
from navigator_auth.conf import AUTH_SESSION_OBJECT          # already imported in credentials.py and tenant.py
```

### Existing Signatures to Use
```python
# querysource/odata/errors.py
ERROR_STATUS: dict[str, int]                       # parse unsupported cost not_found schema unauthorized forbidden execution
class ODataError(QueryException): def __init__(self, kind, message, *, target=None); status; to_dict()
# querysource/odata/credentials.py
def _error_response(status: int, *, challenge: bool = False) -> web.Response
async def odata_challenge_middleware(request, handler) -> web.StreamResponse
def bind_identity(request) -> ODataIdentity        # seeds request["user_session"] twice (API key, Entra)
# querysource/handlers/tenant.py — TenantQueryHandler.service_query seeds the same mapping
```
The mapping is `{"user_id", "username", "userinfo": claims, AUTH_SESSION_OBJECT: claims}`. The Entra branch passes
`claims.get("username") or entra_claims.get("preferred_username")` as the user name.

### Does NOT Exist
- ~~`web.HTTPException` only for errors~~ — it includes redirects; test `exc.status >= 400`.
- ~~`odata.payload` in `credentials.py`~~ — do not import it: the middleware builds its own body.
- ~~a module-level `AUTH_SESSION_OBJECT` in `request_gate.py`~~ — that module imports it lazily; do the same.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/odata/errors.py", "action": "MODIFY"},
    {"path": "querysource/odata/credentials.py", "action": "MODIFY"},
    {"path": "querysource/auth/request_gate.py", "action": "MODIFY"},
    {"path": "querysource/handlers/tenant.py", "action": "MODIFY"},
    {"path": "docs/ODATA.md", "action": "MODIFY"},
    {"path": "tests/auth/test_odata_credentials.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/odata/credentials.py#_error_response",
    "sym:querysource/odata/credentials.py#odata_challenge_middleware",
    "sym:querysource/odata/credentials.py#bind_identity",
    "sym:querysource/handlers/tenant.py#TenantQueryHandler.service_query"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Add the kinds — *why*: `ODataError` refuses an unknown kind; TASK-1017 also uses `unavailable`.
2. Add and use the seeder — *why*: a pure move, provable by the existing tests.
3. Widen the middleware, then tests and docs.

### `querysource/odata/errors.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"forbidden": 403,')
# AFTER — insert below `"forbidden": 403,`
    "method_not_allowed": 405,
    "unavailable": 503,
```

### `querysource/auth/request_gate.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def enforce_request_pbac(')
# BEFORE — insert above `async def enforce_request_pbac(`
def seed_user_session(request: web.Request, claims: dict[str, Any], *, username: str | None = None) -> None:
    """Bind verified claims as the request-local session, without loading or creating a stored one.

    Args:
        request: The current request.
        claims: Verified claims of the caller; ``user_id`` is required.
        username: Overrides ``claims["username"]``.
    """
    from navigator_auth.conf import AUTH_SESSION_OBJECT

    request["user_session"] = {
        "user_id": claims["user_id"],
        "username": username or claims.get("username"),
        "userinfo": claims,  # PostgreSQL credential profile
        AUTH_SESSION_OBJECT: claims,
    }
```
In `tenant.py` keep the comment that explains why no stored session is loaded.

### `querysource/odata/credentials.py` (MODIFY)
```python
_STATUS_KINDS: dict[int, str] = {
    400: "parse", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed", 503: "unavailable",
}
_KEPT_HEADERS: tuple[str, ...] = ("Allow", "Retry-After")
```
```python
# REPLACE the tail of odata_challenge_middleware, from `try:` / `response = await handler(request)`
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        if exc.status < 400:
            raise
        response = exc
    else:
        if response.status < 400 or (response.status not in (401, 403) and "OData-Version" in response.headers):
            return response
    return _error_response(response.status, challenge=response.status == 401, source=response.headers)
```
FILL IN: `_error_response(status, *, challenge=False, source=None)` — bounded by: 401 and 403 keep today's text; any
other text is `http.HTTPStatus(status).phrase`; an unmapped 4xx uses code `parse`, an unmapped 5xx `execution`, and the
response keeps the original status (the body's code may map to another one). Copy only `_KEPT_HEADERS` from `source`.

**Why**: a raised `HTTPException` is itself a response, so both cases share one exit. The status must not change: the
audit middleware outside this one records it.

### FILL IN checklist
- [ ] `_error_response` mapping and headers
- [ ] tests: raised and returned 400/404/405/503, unmapped 418 and 502, 302 re-raised, an OData 404 body returned unchanged, no downstream text in the body
- [ ] `docs/ODATA.md`: `405 method_not_allowed` and `503 unavailable` rows; correct "A method other than GET is not routed." if it now misleads

## Acceptance Criteria

- [ ] Every HTTP error under `/odata` has `OData-Version: 4.0`, an OData envelope and its original status; `Allow` survives a 405.
- [ ] Paths outside `/odata` behave as before, and 401/403 behave exactly as the existing tests require.
- [ ] The session mapping literal exists once in the package.
- [ ] `ruff check` passes on every touched Python file.

## Validation Commands

- `pytest tests/auth/test_odata_credentials.py -q`
- `pytest tests/odata/test_errors.py -q`
- `pytest tests/odata/test_docs.py -q`
- `pytest tests/auth/test_service_apikey.py -q`
- `pytest tests/auth/test_service_troctoken.py -q`
- `pytest tests/handlers/test_odata_wiring.py -q`

## Completion Note


- Task: TASK-1016
- Feature: querysource-powerbi
- Implementation SHA: f404c2cf555c98278e7c61ba32d6ff501b3fa4af
- Closed at (UTC): 2026-12-29T20:31:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| checks | merge tier 2284 passed, 3 skipped; engine lint not performed (black missing) |
| reuse | Decision R2 envelope (_error_response extended), R3 http.HTTPStatus, R7 seed_user_session; no existing seeder found |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 114s · Tokens: 79708 total |
