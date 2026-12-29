---
type: feature
base_branch: dev
projects: [querysource]
tags: [security, multiquery, abac, credentials]
docs:
  policy: none
  pages: []
---

# Feature Specification: MultiQuery access parity: source checks, caller identity and per-user database credentials

**Feature ID**: FEAT-192
**Date**: 2026-12-29
**Author**: sdd-fix (agent:sdd-fix:dfc8dddd) for Jesus Lara
**Status**: approved
**Target version**: 5.5.x

> Written by `/sdd-fix --top 5` from ledger issues: `issue:19805cc60f72`, `issue:9348f73c3c42`, `issue:ebb0ccf091b0`, `issue:a4298ea2e6bf`, `issue:4eba53b2d741`, `issue:ba2123d007f5`, `issue:f1ec6708e3e1`, `issue:2817f29b8df3`, `issue:848ca4a068f2`.

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-189 opened stored MultiQuery to API keys, and its review found places where a MultiQuery child is treated differently from the same
slug run alone, plus an older defect under all of them:

- **Database credentials.** Per-user and profile overrides (`PG_<USER>_*`, FEAT-091) are resolved and then discarded: `AsyncDB` gets both
  `dsn` and `params`, and asyncdb's `pg` driver connects with the DSN only. Every caller connects with the shared user. An earlier attempt to
  pass the owner's context to keyed children (`e46bcfa1`) had no effect for this reason and was reverted (`617c54cd`).
- **Source checks.** `driver:use` is always evaluated on `db`, because no provider declares `driver`. Session and bearer MultiQuery check no
  `datasource:use` or `driver:use` for children. The checks are duplicated in two handlers.
- **Row filtering.** Session MultiQuery gives children no identity, so every `user_filtering` child is denied.
- **Denials.** A keyed child denied by row filtering answers 403, not the 404 that FEAT-189 AC 3 requires.

This feature covers ledger groups `fixgroup:cb00e445eb77` and `fixgroup:103da1f702c3` together, because the keyed-credentials issue has no
effect until the DSN issue is fixed.

### Goals

- G1. A resolved per-user or profile override is the user the connection really uses.
- G2. Results read with an override never reach another caller through the result cache.
- G3. A MultiQuery child gets the same `datasource:use` and `driver:use` checks, row filters and credentials as the slug run alone.
- G4. A keyed child denial answers 404 whatever refused it.
- G5. One implementation of the source checks.

### Non-Goals

- Overrides for definitions with `provider: db`: `get_provider` opens them with the role DSN and never consults the resolver. Applying overrides there would change the user of most queries; it needs its own decision (see §8).
- Overrides for drivers other than PostgreSQL (FEAT-091 v1 scope).
- Principal propagation to remote workers.
- Switching `handlers/qsurl.py` and `handlers/odata.py` to the shared helper: owned by `agent:sdd-fix:8f2c6641`, after this feature is on `dev`.

---

## 2. Architectural Design

### Overview

1. **Override resolution.** `pgDriver.override_for(session, app)` returns the resolved credentials only for the user and profile tiers. The
   resolver's third tier (`default:<prefix>`) is the plain `PG_*` configuration, **not** an override: using it for a named datasource would
   silently move that datasource to the default server.
2. **Connection.** `Connection._connection_args(source, session, app, default=...)` returns `(dsn, params, scope)`. With an override the DSN is
   built from the resolved values, user and password percent-encoded. For the driver's default connection any override applies. For a named
   datasource it applies only when host, port and database match the datasource, so an override can change the user but never the
   destination; otherwise the shared credentials stay and a warning is logged.
   A per-user override wins over the `QS_MULTIQUERY_USER` role credentials in `default_driver`.
3. **Cache.** `scope` is a hash of host, port, database and user (never the password). It is part of the result-cache key only when an
   override is in use, so every existing key stays valid.
4. **Source checks.** `AbstractHandler._enforce_source_use(request, query)` checks a built query; `_enforce_sources(request, names)` checks
   names. Driver name rule: provider `db` stays `db` (documented in HARDENING.md); a registered datasource gives its `.driver`; anything else
   gives its own name.
5. **Children.** MultiQS gives every child the caller's principal, claims and `(app, session)` credential context. It enforces nothing new
   with them: for a session caller `MultiQS._principal` stays `None`, so the principal preflight and its error collapsing stay keyed-only.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `CredentialResolver.resolve` | uses | tier is read from `ResolvedCredentials.source` |
| `result_cache_key` | extends | optional `credential_scope` |
| `MultiQS(authorize_children=...)` | extends | runs for every HTTP caller, raw children included |
| `handlers/odata.py`, `handlers/qsurl.py` | later consumers | contract agreed: `_enforce_source_use(request, query) -> tuple[str \| None, str \| None]` |

---

## 3. Module Breakdown

### Module 1: Credential overrides
- **Path**: `querysource/datasources/drivers/pg.py`, `querysource/interfaces/connections.py`, `querysource/auth/credentials.py`, `tests/interfaces/test_credential_override.py`

```python
class pgDriver(SQLDriver):
    def override_for(self, session, app=None) -> ResolvedCredentials | None: ...   # user or profile tier only
class Connection:
    def credential_scope(self, provider: str, session=None, app=None) -> str | None: ...   # None without an override
```

### Module 2: Cache isolation
- **Path**: `querysource/cache_identity.py`, `querysource/interfaces/queries.py`, `querysource/queries/qs.py`, `querysource/providers/semantic.py`

```python
def result_cache_key(identity, revision: str, provider_checksum: str, credential_scope: str | None = None) -> str: ...
```

### Module 3: Shared source checks
- **Path**: `querysource/handlers/abstract.py`, `querysource/handlers/service.py`, `tests/handlers/test_source_use_checks.py`

```python
class AbstractHandler:
    async def _enforce_source_use(self, request, query) -> tuple[str | None, str | None]: ...
    async def _enforce_sources(self, request, datasources: Iterable[str], drivers: Iterable[str] = ()) -> None: ...
```

### Module 4: MultiQuery child authorization
- **Path**: `querysource/handlers/multi.py`, `querysource/queries/multi/__init__.py`

### Module 5: Child identity and credentials
- **Path**: `querysource/handlers/multi.py`, `querysource/queries/multi/__init__.py`, `querysource/queries/multi/sources/query.py`, `querysource/queries/multi/sources/executors.py`, `querysource/queries/obj.py`, `querysource/providers/semantic.py`

### Module 6: Keyed denials, documentation and lint
- **Path**: `querysource/handlers/multi.py`, `policies/HARDENING.md`, `tests/conftest.py`

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Credential overrides | R7 | `CredentialResolver.resolve` — verified: `querysource/auth/credentials.py:181`. Nothing builds a DSN from resolved values: Does NOT Exist `pgDriver.override_for` (query: `grep -rn "def override_for" querysource/`) | G1 | 2 public methods, 1 private | ~75 |
| M2: Cache isolation | R6 | `result_cache_key` — verified: `querysource/cache_identity.py:65` | G2 | one optional argument and its callers | ~20 |
| M3: Shared source checks | R7 | `AbstractHandler._enforce_pbac` — verified: `querysource/handlers/abstract.py:335`. No shared check: Does NOT Exist `AbstractHandler._enforce_source_use` (query: `grep -rn "_enforce_source_use" querysource/`) | G3, G5 | 2 methods, replaces 2 copies | ~50 |
| M4: MultiQuery child authorization | R6 | `QueryHandler._authorize_children` — verified: `querysource/handlers/multi.py:387` | G3 | wiring and two small corrections | ~30 |
| M5: Child identity and credentials | R6 | `principal_from_session` — verified: `querysource/semantic/governance.py:17` | G3 | one argument through the child path (as in `e46bcfa1`) | ~45 |
| M6: Keyed denials, documentation and lint | R6 | `UserFilterDenied` branch — verified: `querysource/handlers/multi.py:903` | G4 | one condition | ~5 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 2 · deferred 0 · est. new LOC 225

### Worktree Strategy

One worktree. M1 and M3 have no dependency between them and run concurrently. M2 needs M1; M4 needs M3; M5 needs M1, M2 and M4; M6 needs M5.
`handlers/multi.py` and `queries/multi/__init__.py` are shared by M4, M5 and M6, so those are serialized. M6 edits `tests/conftest.py` and runs alone.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_override_builds_encoded_dsn` | M1 | password with `@:/?#%` round-trips through the DSN |
| `test_default_tier_is_not_an_override` | M1 | `PG_*` in the environment never moves a named datasource |
| `test_named_datasource_never_changes_destination` | M1 | another host, port or database keeps the shared DSN |
| `test_get_datasource_binds_the_name` | M1 | the name is `$1`, never in the SQL text |
| `test_cache_key_unchanged_without_override` | M2 | same key as today |
| `test_cache_key_differs_per_override` | M2 | two users, two keys; the password is not an input |
| `test_driver_name_rule` | M3 | `db`, a datasource, a plain driver name |
| `test_session_children_need_source_use` | M4 | a denied datasource or driver answers 404 and no child starts |
| `test_grant_with_extra_wildcard_is_refused` | M4 | `[slug:report, slug:*]` answers 403 |
| `test_session_child_rows_are_filtered` | M5 | the real parser renders the predicate of the caller's claim |
| `test_two_callers_are_isolated` | M5 | concurrent runs never share claims or credentials |
| `test_keyed_row_filter_denial_is_404` | M6 | through the real `QueryObject` |

### Validation Contract

tests:
- tests/datasources/test_pg_params_for.py
- tests/datasources/test_driver_factory_session.py
- tests/interfaces/test_credential_override.py
- tests/interfaces/test_db_role_wiring.py
- tests/auth/test_credentials.py
- tests/tenants/test_tenant_result_cache.py
- tests/handlers/test_source_use_checks.py
- tests/handlers/test_queryservice_pbac_smoke.py
- tests/handlers/test_multiquery_pbac_smoke.py
- tests/handlers/test_multiquery_stored_preflight.py
- tests/auth/test_apikey_multiquery.py
- tests/multi/test_multiqs_principal.py
- tests/test_multiqs_principal_propagation.py
- tests/providers/test_semantic_provider.py
- tests/qsurl/test_qs_residual.py
- tests/auth/test_service_apikey.py
- tests/auth/test_service_troctoken.py
markers: none

## 5. Acceptance Criteria

- [ ] AC1. With a user or profile override, the DSN given to `AsyncDB` by `datasource()` and `default_driver()` carries the resolved user and password, percent-encoded, and connects to the resolved host, port and database.
- [ ] AC2. The resolver's default tier never changes a connection. An override whose host, port or database differs from a named datasource is not applied to it, and a warning without secrets is logged.
- [ ] AC3. A per-user override wins over `QS_MULTIQUERY_USER` in `default_driver('pg')`; without one the role credentials are used as today.
- [ ] AC4. The username and `credential_profile` are found in a real navigator-auth session (`session[AUTH_SESSION_OBJECT]`) as well as at the top level.
- [ ] AC5. The result-cache key is byte-for-byte unchanged without an override, and differs between two override users. No password is part of it.
- [ ] AC6. `_enforce_source_use` and `_enforce_sources` implement the driver name rule of §2.4 and answer 404 on a denial or a lookup error. No other copy of the checks remains in `service.py` or `multi.py`.
- [ ] AC7. Every HTTP MultiQuery caller needs `datasource:use` and `driver:use` for each child, raw children included, before any child starts. With PBAC disabled nothing changes.
- [ ] AC8. A grant that lists any wildcard slug pattern is refused for a keyed run, even when it also lists the exact slug.
- [ ] AC9. A session or bearer MultiQuery child with `user_filtering` returns the rows that the single stored query route returns for the same caller, superusers included.
- [ ] AC10. Claims are used for a child only when their `user_id` equals the principal's; a mismatch or a `for_authz` principal gets no claims.
- [ ] AC11. Keyed and session children, semantic ones included, connect with the caller's override.
- [ ] AC12. A keyed child denied by row filtering or by the semantic layer answers 404 through the real `QueryObject`; a session caller still gets 403 for row filtering.
- [ ] AC13. `get_datasource` passes the name as a bound parameter; a regression test proves it.
- [ ] AC14. `policies/HARDENING.md` describes the driver names, the checks on children, the override rules and the user/profile name collision.
- [ ] AC15. Every test in the Validation Contract passes; `ruff check` passes on the changed files, `tests/conftest.py` included.

---

## 6. Codebase Contract

> Verified against `5cb3a699` (origin/dev, 2026-12-29).

```python
from querysource.auth.credentials import CredentialResolver, ResolvedCredentials   # querysource/auth/credentials.py
from querysource.auth.user_filter import session_userinfo                          # querysource/auth/user_filter.py:133
from querysource.semantic.governance import principal_from_session                 # querysource/semantic/governance.py:17
from querysource.db_roles import role_credentials                                  # querysource/db_roles.py:105
from navigator_auth.conf import AUTH_SESSION_OBJECT
# querysource/interfaces/connections.py
async def default_driver(self, driver: str, session=None, app=None) -> Any          # line 211
async def get_provider(self, entry: dict, session=None, app=None)                   # line 294
async def get_datasource(self, name: str)                                           # line 357; False when missing
async def datasource(self, name: str = 'default', session=None, app=None)           # line 434
# querysource/cache_identity.py
def result_cache_key(identity: QueryIdentity, revision: str, provider_checksum: str) -> str   # line 65
```

### Does NOT Exist (Anti-Hallucination)

- ~~`pgDriver.override_for`~~, ~~`Connection.credential_scope`~~, ~~`AbstractHandler._enforce_source_use`~~, ~~`AbstractHandler._enforce_sources`~~ — created by this feature.
- ~~a `driver` attribute on provider classes~~ — only the semantic provider sets `_driver`; do not add one to the others.
- ~~`credential_context` on `MultiQS`, `ThreadQuery` or `QueryObject`~~ — reverted in `617c54cd`; re-created here.
- ~~`get_datasource` with an interpolated name~~ — already `WHERE name = $1` on `dev`; only the test is missing.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `querysource/datasources/drivers/pg.py` | MODIFY | `def params_for(self, session, app=None) -> dict:` | `querysource/datasources/drivers/pg.py:59` | 1 |
| `querysource/auth/credentials.py` | MODIFY | `def _extract_username(self, session)` | `querysource/auth/credentials.py:78` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `conn_params = source.params_for(session, app)` | `querysource/interfaces/connections.py:461` | 1 |
| `querysource/interfaces/connections.py` | MODIFY | `conn_params = default.params_for(session, app)` | `querysource/interfaces/connections.py:275` | 1 |
| `querysource/cache_identity.py` | MODIFY | `def result_cache_key(` | `querysource/cache_identity.py:65` | 1 |
| `querysource/interfaces/queries.py` | MODIFY | `def result_cache_key(self, provider_checksum: str) -> str:` | `querysource/interfaces/queries.py:244` | 1 |
| `querysource/queries/qs.py` | MODIFY | `self._conn, self._provider = await self.connection.get_provider(` | `querysource/queries/qs.py:272` | 3 |
| `querysource/providers/semantic.py` | MODIFY | `source, connection = await manager.datasource(` | `querysource/providers/semantic.py:78` | 1 |
| `querysource/handlers/abstract.py` | MODIFY | `async def _enforce_owned_slug(` | `querysource/handlers/abstract.py:370` | 1 |
| `querysource/handlers/service.py` | MODIFY | `# PBAC: enforce datasource:use and driver:use after provider is resolved.` | `querysource/handlers/service.py:376` | 1 |
| `querysource/handlers/multi.py` | MODIFY | `async def _authorize_children(` | `querysource/handlers/multi.py:387` | 1 |
| `querysource/queries/multi/__init__.py` | MODIFY | `await self._authorize_children(child_definitions)` | `querysource/queries/multi/__init__.py:852` | 1 |
| `querysource/queries/multi/__init__.py` | MODIFY | `claims = session_userinfo(self._user_session)` | `querysource/queries/multi/__init__.py:913` | 1 |
| `querysource/queries/multi/sources/executors.py` | MODIFY | `claims = {"userinfo": userinfo} if userinfo else {}` | `querysource/queries/multi/sources/executors.py:121` | 1 |
| `querysource/queries/multi/sources/query.py` | MODIFY | `execute_kwargs["userinfo"] = self._user_info` | `querysource/queries/multi/sources/query.py:106` | 1 |
| `querysource/queries/obj.py` | MODIFY | `_pbac_session = None` | `querysource/queries/obj.py:77` | 2 |
| `policies/HARDENING.md` | MODIFY | `driver:use` sobre `driver:db`` | `policies/HARDENING.md:394` | 1 |
| `tests/interfaces/test_credential_override.py` | CREATE | — | — | — |
| `tests/handlers/test_source_use_checks.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Known Risks / Gotchas

- **Upgrade effect**: `PG_<USER>_*` and `PG_<PROFILE>_*` variables that were silently ignored start to work. An operator must review them before upgrading.
- **Upgrade effect**: policies that grant `driver:use` only on `driver:db` stop matching queries on other drivers. The shipped `authorized.yaml` grants `driver:*` and is not affected.
- User and profile names share one variable namespace: a user named like a profile gets that profile's credentials, and `a.b`, `a-b` and `a_b` collide. This exists since FEAT-091 but matters once overrides work: document it.
- `get_datasource` runs a database query for every unregistered name. Look a name up only when PBAC is enabled.
- Children run in threads with their own loop: pass plain values, never objects bound to the request's loop.
- A session child now gives the semantic provider a principal, so its governance checks run for it as on the single route.

### External Dependencies

None.

---

## 8. Open Questions

- [ ] Should overrides also apply to `provider: db` definitions? Today they never do, and most stored queries use `db`. Not blocking; out of scope here — *Owner: Jesus Lara*
- [ ] Confirm that a per-user override should win over the read-only `QS_MULTIQUERY_USER` role. The spec follows the issue; the consequence is that an override user must itself be read-only — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

Status: skipped (`/sdd-fix` authors the spec from ledger issues; there is no exploration document).

---

## 10. Documentation

- **Policy**: `none`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-29 | sdd-fix | Initial version from the ledger group |
