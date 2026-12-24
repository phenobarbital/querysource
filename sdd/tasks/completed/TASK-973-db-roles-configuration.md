# TASK-973: Add database roles and their configuration

**Feature**: FEAT-187 — Separate PostgreSQL users per QuerySource function
**Spec**: `sdd/specs/qs-multi-users.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1. Every other task asks this module which DSN a function must use.

---

## Scope

- Read the ten `QS_*_USER` / `QS_*_PWD` variables in `conf.py`.
- Create `querysource/db_roles.py` with the roles, validation, fallbacks and URL quoting.
- Write the unit tests.

**NOT in scope**: connecting any existing code to the roles (TASK-974, TASK-975, TASK-976).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/db_roles.py` | CREATE | Roles, credentials and DSN lookup |
| `querysource/conf.py` | MODIFY | Ten new values |
| `tests/test_db_roles.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `f555ca20`. Use these exact names. If you need something not listed, verify it first.
> FEAT-185 and FEAT-186 edit some of these files: re-check line numbers if they merged first.

### Verified Imports
```python
from navconfig import BASE_DIR, config      # conf.py:6
from querysource import conf                # the module; db_roles reads its values
```

### Existing Signatures to Use
```python
# querysource/conf.py
DBHOST, DBUSER, DBPWD, DBNAME, DBPORT                      # lines 23-28
default_dsn, async_default_dsn, sqlalchemy_url             # lines 32-34
PG_HOST, PG_USER, PG_PWD, PG_DATABASE, PG_PORT             # lines 38-42
asyncpg_url                                                # line 44
# querysource/datasources/drivers/pg.py:45
def params(self) -> dict    # keys: host, port, username, password, database
```

### Does NOT Exist
- ~~`querysource.db_roles`~~ and every `QS_*_USER` / `QS_*_PWD` value in `conf`: this task creates them
- ~~`config.getstr`~~: use `config.get`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/db_roles.py",
      "action": "CREATE"
    },
    {
      "path": "querysource/conf.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_db_roles.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/datasources/drivers/pg.py#pgDriver.params"
  ]
}
```

---

## Implementation Notes

- `db_roles` imports only the stdlib and `querysource.conf`. `interfaces/connections.py` will import it, so any other import risks a cycle.
- An unset role must return the `conf` string itself, not a rebuilt one: `DBPWD` is not percent-encoded there today.
- `role_user` is an addition to the spec skeleton. The startup log of TASK-974 needs it.
- The error message names the variables and never a value.

---

## Implementation Blueprint

> Write each block to its path, then complete every `FILL IN`. Do not change names, signatures or paths.

### Steps (in order)
1. Add the ten values to `conf.py`. *Why*: the module reads them by name at import.
2. Create `db_roles.py` from the two blocks below, in one file. *Why*: the code was run against asyncpg and SQLAlchemy parsing when this task was written.
3. Write the tests.

### `querysource/conf.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'SQLALCHEMY_DATABASE_URI = database_url' querysource/conf.py)
# AFTER — insert below `SQLALCHEMY_DATABASE_URI = database_url` (verified: conf.py:47)

# Optional PostgreSQL user per function (FEAT-187, querysource/db_roles.py).
# Unset: executor and MultiQuery reads use PG_*, everything else uses DB*.
QS_DATASOURCES_USER = config.get('QS_DATASOURCES_USER')
QS_DATASOURCES_PWD = config.get('QS_DATASOURCES_PWD')
QS_MANAGEMENT_USER = config.get('QS_MANAGEMENT_USER')
QS_MANAGEMENT_PWD = config.get('QS_MANAGEMENT_PWD')
QS_EXECUTOR_USER = config.get('QS_EXECUTOR_USER')
QS_EXECUTOR_PWD = config.get('QS_EXECUTOR_PWD')
QS_MULTIQUERY_USER = config.get('QS_MULTIQUERY_USER')
QS_MULTIQUERY_PWD = config.get('QS_MULTIQUERY_PWD')
QS_MULTIQUERY_WRITE_USER = config.get('QS_MULTIQUERY_WRITE_USER')
QS_MULTIQUERY_WRITE_PWD = config.get('QS_MULTIQUERY_WRITE_PWD')
```

### `querysource/db_roles.py` (CREATE, part 1)
```python
"""PostgreSQL users per QuerySource function (FEAT-187).

Each role may have its own user and password. Host, port and database always come from the
family the role falls back to (``DB*`` or ``PG_*``). An unset role uses today's DSN.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from urllib.parse import quote

from querysource import conf


class DBRole(str, Enum):
    """QuerySource functions that can connect with their own PostgreSQL user."""

    DATASOURCES = "datasources"
    MANAGEMENT = "management"
    EXECUTOR = "executor"
    MULTI_READ = "multiquery"
    MULTI_WRITE = "multiquery_write"


# Role -> prefix of its variables (<prefix>_USER, <prefix>_PWD).
_PREFIXES: dict[DBRole, str] = {
    DBRole.DATASOURCES: "QS_DATASOURCES",
    DBRole.MANAGEMENT: "QS_MANAGEMENT",
    DBRole.EXECUTOR: "QS_EXECUTOR",
    DBRole.MULTI_READ: "QS_MULTIQUERY",
    DBRole.MULTI_WRITE: "QS_MULTIQUERY_WRITE",
}
# Roles that fall back to the read-only PG_* user; the others fall back to DB*.
_READ_ONLY: frozenset[DBRole] = frozenset({DBRole.EXECUTOR, DBRole.MULTI_READ})


@dataclass(frozen=True, slots=True)
class RoleCredentials:
    """Explicitly configured PostgreSQL user of a role."""

    role: DBRole
    user: str
    password: str = field(repr=False)
    host: str
    port: int | str
    database: str

    def _url(self, scheme: str) -> str:
        """Build a URL with user and password percent-encoded."""
        user, password = quote(self.user, safe=""), quote(self.password, safe="")
        return f"{scheme}://{user}:{password}@{self.host}:{self.port}/{self.database}"

    @property
    def dsn(self) -> str:
        """asyncpg DSN (postgres://), with user and password percent-encoded."""
        return self._url("postgres")

    @property
    def sqlalchemy_url(self) -> str:
        """Sync SQLAlchemy URL (postgresql://), percent-encoded."""
        return self._url("postgresql")

    @property
    def async_sqlalchemy_url(self) -> str:
        """Async SQLAlchemy URL (postgresql+asyncpg://), percent-encoded."""
        return self._url("postgresql+asyncpg")
```

### `querysource/db_roles.py` (CREATE, part 2: append to part 1; `params` is a method of `RoleCredentials`)
```python
    def params(self) -> dict[str, Any]:
        """Same keys as pgDriver.params(): host, port, username, password, database."""
        return {
            "host": self.host,
            "port": self.port,
            "username": self.user,
            "password": self.password,
            "database": self.database,
        }


def build_credentials(role: DBRole, user: str | None, password: str | None) -> RoleCredentials | None:
    """Return the credentials, or None when both values are empty.

    Raises:
        RuntimeError: Only one of user and password is set.
    """
    if not user and not password:
        return None
    if not user or not password:
        prefix = _PREFIXES[role]
        raise RuntimeError(f"Incomplete PostgreSQL settings: set both {prefix}_USER and {prefix}_PWD, or neither.")
    if role in _READ_ONLY:
        host, port, database = conf.PG_HOST, conf.PG_PORT, conf.PG_DATABASE
    else:
        host, port, database = conf.DBHOST, conf.DBPORT, conf.DBNAME
    return RoleCredentials(role=role, user=user, password=password, host=host, port=port, database=database)


# Built at import: an incomplete configuration stops startup.
_CREDENTIALS: dict[DBRole, RoleCredentials | None] = {
    role: build_credentials(role, getattr(conf, f"{prefix}_USER"), getattr(conf, f"{prefix}_PWD"))
    for role, prefix in _PREFIXES.items()
}


def role_credentials(role: DBRole) -> RoleCredentials | None:
    """Return the configured credentials of a role, or None when it uses its fallback."""
    return _CREDENTIALS[role]


def role_user(role: DBRole) -> str | None:
    """Return the user a role connects with: its own, or the one of its default fallback."""
    if (credentials := role_credentials(role)) is not None:
        return credentials.user
    return conf.PG_USER if role in _READ_ONLY else conf.DBUSER


def role_dsn(role: DBRole, *, fallback: str | None = None) -> str:
    """Return the role DSN; when unset, `fallback` or the role's default DSN, unmodified."""
    if (credentials := role_credentials(role)) is not None:
        return credentials.dsn
    if fallback is not None:
        return fallback
    return conf.asyncpg_url if role in _READ_ONLY else conf.default_dsn
```
**Why this shape**: building `_CREDENTIALS` at import makes an incomplete configuration stop startup (spec §2, Validation).
`role_dsn` looks the role up on every call, so tests can replace one entry.

### FILL IN checklist
- [ ] Tests in `tests/test_db_roles.py`; bounded by the spec §4 rows for M1

---

## Acceptance Criteria

- [ ] With nothing set, every role returns the identical `conf` string (`is`, not only `==`)
- [ ] A configured role keeps the host, port and database of its fallback family
- [ ] Only a user, or only a password, raises `RuntimeError` naming both variables and no value; empty strings count as unset
- [ ] A password with `@ / : %` survives parsing of the three URLs
- [ ] The password is absent from `repr()`
- [ ] The Validation Commands pass, and `ruff check` reports no new findings in the changed files

---

## Validation Commands

- `pytest tests/test_db_roles.py -q`

---

## Test Specification

Do not depend on the developer's `.env`: replace `_CREDENTIALS` entries, and call `build_credentials` directly.
```python
# tests/test_db_roles.py
import pytest
from sqlalchemy.engine import make_url

from querysource import conf, db_roles
from querysource.db_roles import DBRole, build_credentials, role_dsn

PASSWORD = "p@/:% w#?"
READ_ONLY = {DBRole.EXECUTOR, DBRole.MULTI_READ}


@pytest.fixture
def unset_roles(monkeypatch):
    for role in DBRole:
        monkeypatch.setitem(db_roles._CREDENTIALS, role, None)


@pytest.mark.parametrize("role", list(DBRole))
def test_unset_roles_keep_current_dsn(unset_roles, role):
    assert role_dsn(role) is (conf.asyncpg_url if role in READ_ONLY else conf.default_dsn)


@pytest.mark.parametrize("user,password", [("someone", None), ("someone", ""), (None, "marker"), ("", "marker")])
def test_partial_credentials_fail(user, password):
    with pytest.raises(RuntimeError) as exc:
        build_credentials(DBRole.MANAGEMENT, user, password)
    assert "QS_MANAGEMENT_USER" in str(exc.value) and "QS_MANAGEMENT_PWD" in str(exc.value)
    assert "marker" not in str(exc.value) and "someone" not in str(exc.value)

# FILL IN: test_unset_fallback_argument: role_dsn(DATASOURCES, fallback=conf.asyncpg_url) returns that object
# FILL IN: test_empty_values_are_unset: ("", "") and (None, None) return None
# FILL IN: test_configured_role: every role; user, and the host, port and database of its family; also role_user
# FILL IN: test_special_characters: make_url for both SQLAlchemy URLs; urllib.parse.urlsplit + unquote for dsn
# FILL IN: test_repr_hides_password
```

---

## Agent Instructions

1. Work in the feature worktree, never on `dev` (`parrot sdd worktree ensure --slug qs-multi-users --feature-id FEAT-187`).
2. Read the spec, and check that every `Depends-on` task is `done` in `sdd/tasks/index/qs-multi-users.json`.
3. Verify the Codebase Contract before writing code. If something moved, update the contract first.
4. Set the task to `in-progress` in the index and commit only that file.
5. Implement from the blueprint, complete every `FILL IN`, and run the Validation Commands.
6. Commit only the files listed above (never `git add .`).
7. Close with `parrot sdd task close TASK-973 qs-multi-users verified`, fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (coder seat gpt-5.6-terra, codex, 1 attempt, 185s)
**Date**: 2026-12-24
**Notes**: Implemented from the blueprint (bf1fbb45, merged d5909886). Review fix a2d91260 removed a global
`sys.modules` stub of `navconfig.logging` from the new test (feedback coder-feedback:0df6cdeb9f83ea9d707549d3,
review coder-review:46928528307c89de93eee13f). Merge-tier run: 22 passed, 1 failed. The failure,
`test_startup_order_before_scheduler`, is environmental: templating writes `templates/.compiled` in the primary
checkout, which is read-only in this sandbox. It was NOT verified as passing anywhere in this session.
The worktree had no compiled extensions; they were built in place with `setup.py build_ext --inplace`.

**Deviations from spec**: none
