# TASK-1008: Isolate cached results by credential override

**Feature**: FEAT-192 — MultiQuery access parity: source checks, caller identity and per-user database credentials
**Spec**: `sdd/specs/handlers-multi-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-1007
**Assigned-to**: unassigned
**Discovered-from**: `issue:2817f29b8df3`

---

## Context

Spec §2.3 (M2). Once overrides work, a cached result read by one database user could be served to another one.

---

## Scope

- Add the optional `credential_scope` to `cache_identity.result_cache_key`.
- Compute the scope in `QS.build_provider` and use it in the composed key.
- Let the semantic provider expose the scope of the datasource it resolves.

**NOT in scope**: passing a session to semantic children (TASK-1011).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/cache_identity.py` | MODIFY | Optional argument |
| `querysource/interfaces/queries.py` | MODIFY | Compose the key |
| `querysource/queries/qs.py` | MODIFY | Compute the scope |
| `querysource/providers/semantic.py` | MODIFY | Expose the scope |
| `tests/tenants/test_tenant_result_cache.py` | MODIFY | Key tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.cache_identity import result_cache_key  # verified: querysource/interfaces/queries.py:22
```

### Existing Signatures to Use
```python
# querysource/cache_identity.py
def result_cache_key(identity: QueryIdentity, revision: str, provider_checksum: str) -> str:  # line 65
# querysource/interfaces/queries.py
def result_cache_key(self, provider_checksum: str) -> str:  # line 244
# querysource/interfaces/connections.py (from TASK-1007)
def credential_scope(self, provider: str, session=None, app=None) -> str | None:
```

### Does NOT Exist
- ~~a cache in `MultiQS`~~ — MultiQuery results are not cached.
- ~~the password in the scope~~ — never an input, not even hashed.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/cache_identity.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/interfaces/queries.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/queries/qs.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/providers/semantic.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/tenants/test_tenant_result_cache.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/cache_identity.py#result_cache_key",
    "sym:querysource/queries/qs.py#QS.build_provider",
    "sym:querysource/providers/semantic.py#semanticProvider._resolve_datasource"
  ]
}
```

---

## Implementation Notes

- The semantic provider's class is `semanticProvider` (lower-case s).

---

## Implementation Blueprint

### Steps (in order)
1. Pin today's key in a test before editing — *why*: AC5 needs byte-for-byte equality.
2. Add the argument, then the callers.

### `querysource/cache_identity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def result_cache_key(' querysource/cache_identity.py)
# change the signature at `def result_cache_key(` (verified: querysource/cache_identity.py:65)
def result_cache_key(
    identity: QueryIdentity, revision: str, provider_checksum: str, credential_scope: str | None = None
) -> str:
    # after building tuple_repr:
    if credential_scope is not None:
        tuple_repr = (*tuple_repr, credential_scope)
```
**Why**: Appending only when present keeps every existing key valid.

### `querysource/queries/qs.py` (MODIFY)
```python
# occurrences: 3 (verified: grep -cF 'self._conn, self._provider = await self.connection.get_provider(' querysource/queries/qs.py)
# insert after the call that starts at `self._conn, self._provider = await self.connection.get_provider(` (verified: querysource/queries/qs.py:272)
# FILL IN: disambiguate — it occurs at lines 272, 340, 391; quote 2-3 lines of context
                self._credential_scope = self.connection.credential_scope(
                    objquery.provider, session=_pbac_session, app=_pbac_app
                )
# initialise self._credential_scope = None where the other private attributes are set
```
**Why**: The same arguments as `get_provider`, so that key and connection agree.

### `querysource/interfaces/queries.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def result_cache_key(self, provider_checksum: str) -> str:' querysource/interfaces/queries.py)
# inside `def result_cache_key(self, provider_checksum: str) -> str:` (verified: querysource/interfaces/queries.py:244)
        scope = getattr(self, "_credential_scope", None) or getattr(self._qs, "credential_scope", None)
        # FILL IN: pass it on; tolerate callers without a built provider
```
**Why**: The semantic provider picks its own datasource, so it reports its own scope.

### `querysource/providers/semantic.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'source, connection = await manager.datasource(' querysource/providers/semantic.py)
# insert below `source, connection = await manager.datasource(` (verified: querysource/providers/semantic.py:78)
            self.credential_scope = manager.credential_scope(self.resource.connection, session=session, app=app)
# set self.credential_scope = None in __init__
```
**Why**: The scope follows the connection the provider opened.

### FILL IN checklist
- [ ] Callers without a provider — AC5

---

## Acceptance Criteria

- [ ] Spec AC5 holds.
- [ ] Two sessions with different overrides get different keys for the same slug, revision and SQL.
- [ ] The read and the write of one run use the same key (`save_cache` receives the composed key).

---

## Validation Commands

- `pytest tests/tenants/test_tenant_result_cache.py -q`
- `pytest tests/providers/test_semantic_provider.py -q`
- `pytest tests/qsurl/test_qs_residual.py -q`

---

## Test Specification

```python
def test_cache_key_unchanged_without_override() -> None:
    """The key equals the literal digest computed before this change."""


def test_cache_key_differs_per_override() -> None: ...
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-multi-tech-debt --feature-id FEAT-192`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1008 handlers-multi-tech-debt verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1008
- Feature: handlers-multi-tech-debt
- Implementation SHA: 31eedde232a9605aff4e3364ca9f9e898f35d7c7
- Closed at (UTC): 2026-12-29T22:56:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | tests/providers/test_semantic_provider.py :: command=pytest tests/providers/test_semantic_provider.py -q :: prerequisite=sidemantic; tests/tenants/test_query_store_contract.py::test_move_route_is_not_shadowed_by_the_meta_route :: command=pytest tests/tenants/ -q :: prerequisite=writable templates/.compiled |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 169s · Tokens: 109827 |
