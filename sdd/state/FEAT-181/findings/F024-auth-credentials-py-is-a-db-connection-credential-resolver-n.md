---
id: F024
query_id: "Q041"
type: read
intent: "Credentials module (API key scoping to stored queries)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-024]
---

# F024 — auth/credentials.py is a DB-connection credential resolver, not API-key scoping

## Summary

`querysource/auth/credentials.py` (224 lines) contains `ResolvedCredentials` and `CredentialResolver`, which resolves DRIVER connection parameters (HOST/PORT/USER/PASSWORD/DATABASE) from environment variables in three tiers: per-user (`<PREFIX>_<USERNAME>_HOST`), profile-from-policy, datasource default. It has nothing to do with API keys or with scoping keys to stored queries — the plan's intent does not match this file. API-key scoping lives in `querysource/handlers/tenant.py::TenantQueryHandler.service_query` and `querysource/queries/query_log.py::query_middleware` (FC-039).

## Citations

- path: `querysource/auth/credentials.py`
  lines: 40-52
  symbol: `CredentialResolver`
  excerpt: |
        """Resolves driver connection params from session + env using a 3-tier lookup.
    
        Resolution order:
          1. Per-user env vars: ``<PREFIX>_<USERNAME>_HOST`` etc.
          2. Profile-from-policy env vars: ``<PREFIX>_<PROFILE>_HOST`` etc.
          3. Datasource default: ``<PREFIX>_HOST`` etc.
    
        Partial sets (only some of the 5 required vars set) fall through to the
        next tier. A warning is logged once per (tier, missing-key-set) pair.
        """
    # (excerpt = lines 41-50)

- path: `querysource/auth/credentials.py`
  lines: 54-62
  symbol: `CredentialResolver.__init__`
  excerpt: |
        def __init__(self, logger: Optional[logging.Logger] = None) -> None:
            """Initialise the resolver.
    
            Args:
                logger: Optional logger; defaults to ``logging.getLogger(__name__)``.
            """
            self._logger = logger or logging.getLogger(__name__)
            # Dedup set: frozenset of (tier_label, missing_key) tuples already warned.
            self._warned: set = set()

- path: `querysource/handlers/tenant.py`
  lines: 299-304
  symbol: `TenantQueryHandler.service_query (claims double as the PostgreSQL credential profile)`
  excerpt: |
                request["user_session"] = {
                    "user_id": claims["user_id"],
                    "username": claims.get("username"),
                    "userinfo": claims,  # PostgreSQL credential profile
                    AUTH_SESSION_OBJECT: claims,
                }

## Notes

- Relevant side effect: for an API-key request the key's claims are stored as `userinfo` with the comment "PostgreSQL credential profile" (`querysource/handlers/tenant.py` L302) — i.e. per-user/per-profile DB credentials can be selected from the caller identity. An Entra principal needs a `username`/profile compatible with `CredentialResolver.sanitize` (L65-76, not read) if per-user credentials are in use.
- Outline only (not read): `_extract_username` L78-93, `_lookup` L95-158, `_build` L160-179, `resolve` L181-224.
