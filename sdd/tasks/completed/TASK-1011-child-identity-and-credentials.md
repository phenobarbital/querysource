# TASK-1011: Give MultiQuery children the caller's identity and credentials

**Feature**: FEAT-192 — MultiQuery access parity: source checks, caller identity and per-user database credentials
**Spec**: `sdd/specs/handlers-multi-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-1007, TASK-1008, TASK-1010
**Assigned-to**: unassigned
**Discovered-from**: `issue:9348f73c3c42`
**Discovered-from**: `issue:a4298ea2e6bf`
**Discovered-from**: `issue:f1ec6708e3e1`

---

## Context

Spec §2.5 (M5). Children get no request, so they lose the caller's principal (session runs), claims and database credentials. `git show e46bcfa1` has the reverted plumbing for the credential context: reuse it, for every caller.

---

## Scope

- Derive the child's principal: `MultiQS._principal`, else `principal_from_session(self._user_session)`.
- Send claims only when their `user_id` equals that principal's and it is not a `for_authz` principal.
- Pass `credential_context=(app, session)` from the handler through `MultiQS`, `ThreadQuery` and `LocalExecutor` to `QueryObject`, and from there to the semantic provider.
- Add the end-to-end tests of `issue:f1ec6708e3e1`.

**NOT in scope**: remote workers, and any new enforcement for session callers in `MultiQS`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/multi.py` | MODIFY | Pass the context |
| `querysource/queries/multi/__init__.py` | MODIFY | Child principal, claims, context |
| `querysource/queries/multi/sources/query.py` | MODIFY | Plumbing |
| `querysource/queries/multi/sources/executors.py` | MODIFY | Plumbing |
| `querysource/queries/obj.py` | MODIFY | Use the context |
| `querysource/providers/semantic.py` | MODIFY | Use the context |
| `tests/test_multiqs_principal_propagation.py` | MODIFY | End-to-end tests |
| `tests/auth/test_apikey_multiquery.py` | MODIFY | Session children now carry a principal |
| `tests/tenants/test_tenant_result_cache.py` | MODIFY | Test double needs the new provider attribute |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.semantic.governance import principal_from_session  # verified: querysource/semantic/governance.py:17
from querysource.auth.user_filter import session_userinfo  # verified: querysource/queries/multi/__init__.py:12
```

### Existing Signatures to Use
```python
# querysource/queries/multi/__init__.py
claims = session_userinfo(self._user_session) if self._principal is not None else {}  # line 913
# querysource/queries/obj.py
class QueryObject(BaseQuery):  # line 21; __init__(..., *, tenant=None, userinfo=None, **kwargs)
# querysource/providers/semantic.py
async def _resolve_datasource(self) -> tuple[str, str]:  # line 69; reads app and session from self._request only
```

### Does NOT Exist
- ~~`credential_context`~~ — not on `dev`; you re-create it.
- ~~passing `request=` to `MultiQS` from the handler~~ — do not: `request` together with `principal` changes how identity is resolved.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/handlers/multi.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/multi/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/multi/sources/query.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/multi/sources/executors.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/obj.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/semantic.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_multiqs_principal_propagation.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/auth/test_apikey_multiquery.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/tenants/test_tenant_result_cache.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/queries/multi/__init__.py#MultiQS",
    "sym:querysource/queries/multi/sources/query.py#ThreadQuery",
    "sym:querysource/queries/multi/sources/executors.py#LocalExecutor.execute",
    "sym:querysource/queries/obj.py#QueryObject.build_provider",
    "sym:querysource/providers/semantic.py#semanticProvider._resolve_datasource",
    "sym:querysource/handlers/multi.py#QueryHandler.query"
  ]
}
```

---

## Implementation Notes

- `tests/auth/test_apikey_multiquery.py::test_session_caller_skips_key_decision` asserts that session
  children get no principal. AC9 requires them to carry the session principal: update that expectation and
  keep the rest of the test (no key decision for a session caller).
- `handlers/multi.py` must read the session with `await self._get_user_session(request)`: with PBAC disabled
  nothing memoizes it, so `request.get('user_session')` would leave children without identity (AC9, AC11).
  Cover the handler passing `credential_context` with a test.
- `app` is only read (`app.get('credential_resolver')`) from the child's thread; the resolver is synchronous and holds no loop.
- If TASK-1010 already changed a line quoted here, re-anchor on the new text.

---

## Implementation Blueprint

### Steps (in order)
1. Write the failing session test first: a `user_filtering` child is denied today.
2. Add the child principal and claims.
3. Add the credential context.
4. Add the isolation test last — *why*: it covers both.

### `querysource/queries/multi/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'claims = session_userinfo(self._user_session)' querysource/queries/multi/__init__.py)
# replace `claims = session_userinfo(self._user_session)` (verified: querysource/queries/multi/__init__.py:913)
                child_principal = self._principal or principal_from_session(self._user_session)
                claims = self._child_claims(child_principal)
                # pass principal=child_principal; self._principal stays as it is: it switches the
                # keyed-only preflight and the error collapsing

    def _child_claims(self, principal: "QSPrincipal | None") -> dict[str, Any]:
        """Return the session claims of ``principal``, or ``{}`` when they describe somebody else."""
        if principal is None or principal.is_authz:
            return {}
        claims = session_userinfo(self._user_session)
        return claims if str(claims.get("user_id")) == str(principal.user_id) else {}
```
**Why**: AC9 and AC10. Replacing `self._principal` instead would turn on keyed behaviour for session callers.

### `querysource/queries/obj.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -cF '_pbac_session = None' querysource/queries/obj.py)
# after the request block that uses `_pbac_session = None` (verified: querysource/queries/obj.py:77)
# FILL IN: disambiguate — it occurs at lines 77, 89; quote 2-3 lines of context
        if self._request is None and self._credential_context:
            _pbac_app, _pbac_session = self._credential_context
```
**Why**: The request keeps priority.

### `querysource/providers/semantic.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'source, connection = await manager.datasource(' querysource/providers/semantic.py)
# before `source, connection = await manager.datasource(` (verified: querysource/providers/semantic.py:78)
            # FILL IN: with no request, take app and session from the credential context — AC11
            #          (check first how unknown provider keyword arguments are handled by the base class)
```
**Why**: Semantic children resolve their own datasource, so the context must reach the provider.

### `querysource/queries/multi/sources/executors.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'claims = {"userinfo": userinfo} if userinfo else {}' querysource/queries/multi/sources/executors.py)
# insert below `claims = {"userinfo": userinfo} if userinfo else {}` (verified: querysource/queries/multi/sources/executors.py:121)
        if credential_context:
            claims["credential_context"] = credential_context
# add credential_context: tuple | None = None to the ABC, LocalExecutor and RemoteExecutor signatures
```
**Why**: Same shape as `e46bcfa1`; the remote executor accepts and ignores it.

### `querysource/queries/multi/sources/query.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'execute_kwargs["userinfo"] = self._user_info' querysource/queries/multi/sources/query.py)
# after the principal block at `execute_kwargs["userinfo"] = self._user_info` (verified: querysource/queries/multi/sources/query.py:106)
        if self._credential_context:
            execute_kwargs["credential_context"] = self._credential_context
```
**Why**: Outside the principal condition: an override may apply without a principal.

### `querysource/handlers/multi.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'user_session=_user_session,' querysource/handlers/multi.py)
# insert below `user_session=_user_session,` (verified: querysource/handlers/multi.py:807)
            # The same app and session the single-query route resolves credentials from.
            credential_context=(request.app, _user_session) if _user_session is not None else None,
```
**Why**: AC11, for every caller.

### FILL IN checklist
- [ ] Semantic provider context — AC11
- [ ] Do not pass the new keyword to providers that would reject it — AC11

---

## Acceptance Criteria

- [ ] Spec AC9, AC10 and AC11 hold.
- [ ] A session run still never calls `enforce_principal`.
- [ ] The predicate test uses the real parser, not the provider arguments.

---

## Validation Commands

- `pytest tests/test_multiqs_principal_propagation.py -q`
- `pytest tests/multi/test_multiqs_principal.py -q`
- `pytest tests/providers/test_semantic_provider.py -q`
- `pytest tests/auth/test_apikey_multiquery.py -q`

---

## Test Specification

```python
async def test_session_child_rows_are_filtered() -> None:
    """A custom claim becomes a predicate in the SQL rendered by the real parser."""


async def test_missing_claim_denies_a_keyed_child() -> None: ...


async def test_claims_of_another_user_are_not_used() -> None: ...


async def test_two_callers_are_isolated() -> None:
    """Two concurrent MultiQS runs: each child sees its own claims and credential context."""
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-multi-tech-debt --feature-id FEAT-192`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1011 handlers-multi-tech-debt verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1011
- Feature: handlers-multi-tech-debt
- Implementation SHA: 431ce145b0648a2c62cb7088cd66567b5aaaf332
- Closed at (UTC): 2026-12-29T23:15:29+00:00
- Fix commits: 1b722d0a56a1ef435d9580e07adba5449785bb82

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| host_deferred | tests/providers/test_semantic_provider.py :: command=pytest tests/providers/test_semantic_provider.py -q :: prerequisite=sidemantic |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 · Duration: 409s · Tokens: 224162 |
