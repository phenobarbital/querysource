---
id: F010
query_id: "Q037"
type: read
intent: "Principal resolution from request (user / api key / tenant)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-010]
---

# F010 — QSPrincipal: frozen identity (user_id, groups, roles, programs, superuser) for request-less callers — it does not resolve anything from a request

## Summary

`querysource/auth/principal.py` (126 lines) defines only `QSPrincipal`, a frozen dataclass used when QS is driven as a library (no aiohttp request): `user_id` (required), `username`, `groups`, `roles`, `programs`, `superuser`, plus informational `tenant_id` and `channel` (logs only — "they never select a store and never enter the evaluation userinfo") and `authz_backend` for the synthetic sessionless identity (`for_authz(backend)` -> user `authz:<backend>`, groups `("authorized", backend)`). `to_userinfo()` renders the navigator-auth userinfo dict the PBAC evaluator reads. Principal resolution FROM A REQUEST is not here: HTTP handlers use the navigator-auth session (`request_gate.get_request_session`, FC-012) and `slug_visibility.resolve_principal` (FC-011).

## Citations

- path: `querysource/auth/principal.py`
  lines: 20-40
  symbol: `QSPrincipal`
  excerpt: |
        user_id: str
        username: str | None = None
        groups: tuple[str, ...] = ()
        roles: tuple[str, ...] = ()
        programs: tuple[str, ...] = ()
        superuser: bool = False
        tenant_id: str | None = None
        channel: str = "library"
        authz_backend: str | None = None
    # (excerpt = lines 32-40)

- path: `querysource/auth/principal.py`
  lines: 66-90
  symbol: `QSPrincipal.for_authz`
  excerpt: |
            identity = f"authz:{backend}"
            return cls(
                user_id=identity,
                username=identity,
                groups=(_AUTHZ_GROUP, backend),
                roles=(),
                programs=(),
                superuser=False,
                tenant_id=tenant_id,
                channel=channel,
    # (excerpt = lines 79-88)

- path: `querysource/auth/principal.py`
  lines: 97-118
  symbol: `QSPrincipal.to_userinfo`
  excerpt: |
            return {
                "username": self.username or self.user_id,
                "user_id": self.user_id,
                "groups": list(self.groups),
                "roles": list(self.roles),
                "programs": list(self.programs),
                "superuser": self.superuser,
            }
    # (excerpt = lines 111-118)

## Notes

- `QS.__init__` accepts `principal: QSPrincipal | None` (`querysource/queries/qs.py` L67), so an OData handler that authenticates a Bearer JWT itself (no navigator session) has a supported way to pass identity down to QS / user-filter compilation without a cookie session.
- No field for an API-key id, Entra `tid`/`oid`, or a "client": such claims would have to be mapped to `user_id` / `groups` / `programs`, or ride in `userinfo` (user-filter attributes resolve "typed principal claim first, then userinfo", FC-023).
