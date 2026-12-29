# TASK-1007: Connect with the resolved per-user credentials

**Feature**: FEAT-192 — MultiQuery access parity: source checks, caller identity and per-user database credentials
**Spec**: `sdd/specs/handlers-multi-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:2817f29b8df3`
**Discovered-from**: `issue:848ca4a068f2`

---

## Context

Spec §2.1, §2.2 (M1). The resolved override is discarded today because asyncdb's `pg` driver connects with the DSN only.

---

## Scope

- Add `pgDriver.override_for`; keep `params_for` and its tests unchanged in behaviour.
- Let `CredentialResolver._extract_username` and the profile lookup read the nested navigator-auth claims.
- Add `Connection._connection_args` and `Connection.credential_scope`, and use the first in `datasource()` and `default_driver()`.
- Add a regression test that `get_datasource` binds the name (`issue:848ca4a068f2`; the code is already fixed on `dev`).

**NOT in scope**: the cache key (TASK-1008), `provider: db` connections and other drivers.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/datasources/drivers/pg.py` | MODIFY | override_for |
| `querysource/auth/credentials.py` | MODIFY | Nested claims |
| `querysource/interfaces/connections.py` | MODIFY | DSN and scope |
| `tests/interfaces/test_credential_override.py` | CREATE | Connection tests |
| `tests/auth/test_credentials.py` | MODIFY | Nested session shape |
| `tests/datasources/test_driver_factory_session.py` | MODIFY | Outdated expectations (Implementation Notes) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from querysource.auth.credentials import ResolvedCredentials  # verified: querysource/auth/credentials.py:18
from querysource.auth.user_filter import session_userinfo  # verified: querysource/auth/user_filter.py:133 — import inside the function (import cycle)
from urllib.parse import quote, urlsplit
```

### Existing Signatures to Use
```python
# querysource/datasources/drivers/pg.py
def params_for(self, session, app=None) -> dict:  # line 59
# querysource/auth/credentials.py
def _extract_username(self, session) -> Optional[str]:  # line 78
# ResolvedCredentials.source: 'user-override', 'profile:<name>' or 'default:<prefix>'
# querysource/interfaces/connections.py
async def default_driver(self, driver: str, session=None, app=None) -> Any:  # line 211
async def datasource(self, name: str = 'default', session=None, app=None):  # line 434
```

### Does NOT Exist
- ~~`AsyncDB(dsn=None, params=...)` as a fix~~ — it yields a broken DSN; always build one.
- ~~`override_for` on other drivers~~ — check with `hasattr`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/datasources/drivers/pg.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/auth/credentials.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/interfaces/connections.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/interfaces/test_credential_override.py",
      "action": "CREATE"
    },
    {
      "path": "tests/auth/test_credentials.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/datasources/test_driver_factory_session.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:querysource/datasources/drivers/pg.py#pgDriver.params_for",
    "sym:querysource/auth/credentials.py#CredentialResolver._extract_username",
    "sym:querysource/interfaces/connections.py#Connection.default_driver",
    "sym:querysource/interfaces/connections.py#Connection.datasource"
  ]
}
```

---

## Implementation Notes

- The resolver reads `os.environ` directly: use `monkeypatch.setenv`.
- Clear `DATASOURCES` entries that a test adds.
- `tests/datasources/test_driver_factory_session.py` may assert that `params_for` is called: move such an assertion to the DSN that `AsyncDB` receives, and say so in the Completion Note.

---

## Implementation Blueprint

### Steps (in order)
1. Write the DSN tests first; capture the arguments by patching `querysource.interfaces.connections.AsyncDB`.
2. Add `override_for` — *why*: `params_for` cannot tell an override from the default tier.
3. Add `_connection_args` and use it in both places — *why*: one rule for the DSN, the parameters and the scope.

### `querysource/datasources/drivers/pg.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def params_for(self, session, app=None) -> dict:' querysource/datasources/drivers/pg.py)
# insert before `def params_for(self, session, app=None) -> dict:` (verified: querysource/datasources/drivers/pg.py:59)
    def override_for(self, session, app=None):
        """Return the caller's user or profile credentials, or None when none applies.

        The resolver's default tier is the plain ``PG_*`` configuration, not an override.
        """
        # FILL IN: share the resolver call with params_for (same arguments: existing tests assert them);
        #          log a warning when the resolver raises, and return None
        if resolved is None or resolved.source.startswith("default:"):
            return None
        return resolved
```
**Why**: AC1 and AC2: the default tier must never be mistaken for an override.

### `querysource/interfaces/connections.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def datasource(self, name: str = 'default', session=None, app=None):' querysource/interfaces/connections.py)
# insert before `async def datasource(self, name: str = 'default', session=None, app=None):` (verified: querysource/interfaces/connections.py:434)
    def _connection_args(self, source, session, app, *, default: bool) -> tuple[str | None, dict, str | None]:
        """Return the DSN, parameters and credential scope for a driver object.

        Args:
            source: Driver object of the connection.
            session: Caller's session, or None.
            app: aiohttp application, or None.
            default: True for the driver's default connection. For a named datasource an override may
                change the user, never the destination.
        """
        override = None
        if session is not None and app is not None and hasattr(source, "override_for"):
            override = source.override_for(session, app)
        # FILL IN: named datasource and a different host, port or database -> warn (no secrets), override = None.
        #          Compare with urlsplit(source.dsn) when there is a DSN, else with source.params() — AC2
        if override is None:
            return source.dsn, source.params(), None
        user, password = quote(override.user, safe=""), quote(override.password, safe="")
        dsn = f"postgres://{user}:{password}@{override.host}:{override.port}/{override.database}"
        # FILL IN: params with the keys of pgDriver.params(); scope = sha256 of JSON [host, port, database, user]
        return dsn, params, scope

    def credential_scope(self, provider: str, session=None, app=None) -> str | None:
        """Return the scope of the override that ``get_provider`` uses for ``provider``, or None."""
        # FILL IN: follow get_provider's order: db, semantic and external -> None; a name in DATASOURCES; default driver

# datasource(): replace the params_for block with
#     dsn, conn_params, _ = self._connection_args(source, session, app, default=False)
# default_driver(): resolve the override BEFORE the db_role branch, and enter that branch only without one — AC3
```
**Why**: One function decides DSN, parameters and scope, so they cannot disagree.

### `querysource/auth/credentials.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _extract_username(self, session)' querysource/auth/credentials.py)
# inside `def _extract_username(self, session)` (verified: querysource/auth/credentials.py:78)
            username = session.get("username") or session.get("user_id")
            if not username:
                claims = session_userinfo(session)
                username = claims.get("username") or claims.get("user_id")
```
**Why**: AC4: navigator-auth nests the claims under `AUTH_SESSION_OBJECT`. The top level keeps priority.

### FILL IN checklist
- [ ] Shared resolver call — AC1
- [ ] Destination check — AC2
- [ ] Role priority — AC3
- [ ] `credential_scope` order — AC5 of the spec, used by TASK-1008

---

## Acceptance Criteria

- [ ] Spec AC1, AC2, AC3, AC4 and AC13 hold.
- [ ] No log line or exception text contains a password.

---

## Validation Commands

- `pytest tests/interfaces/test_credential_override.py -q`
- `pytest tests/datasources/test_pg_params_for.py -q`
- `pytest tests/datasources/test_driver_factory_session.py -q`
- `pytest tests/interfaces/test_db_role_wiring.py -q`
- `pytest tests/auth/test_credentials.py -q`

---

## Test Specification

```python
async def test_override_builds_encoded_dsn(monkeypatch) -> None:
    """Password "p@:/?#%w" round-trips: unquote(urlsplit(dsn).password) equals it."""


async def test_default_tier_is_not_an_override(monkeypatch) -> None:
    """PG_HOST..PG_DATABASE set: a datasource on another host keeps its own DSN."""


async def test_named_datasource_never_changes_destination(monkeypatch) -> None: ...


async def test_override_wins_over_role_credentials(monkeypatch) -> None: ...


async def test_get_datasource_binds_the_name() -> None:
    """queryrow receives the SQL with $1 and the name as a separate argument."""
```

---

## Agent Instructions

1. Work only in the feature worktree (`parrot sdd worktree ensure --slug handlers-multi-tech-debt --feature-id FEAT-192`).
2. Re-check every import, signature and anchor above before editing; if one moved, correct this file first.
3. Implement from the blueprint, complete every `FILL IN`, and stage only the listed files.
4. Run the Validation Commands and `ruff check` on the changed files.
5. Close with `parrot sdd task close TASK-1007 handlers-multi-tech-debt verified`, then fill in the Completion Note.

---

## Completion Note


- Task: TASK-1007
- Feature: handlers-multi-tech-debt
- Implementation SHA: 7af48c44db12b5d934a3c17f93b59bbc2c8f301c
- Closed at (UTC): 2026-12-29T22:44:26+00:00
- Fix commits: d88eda6acef63af30e9ed627d848c46a1c4fe561

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 (attempt 1 gpt-5.6-terra: model not supported) · Duration: 586s · Tokens: n/a |
