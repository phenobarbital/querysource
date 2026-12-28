---
id: FW-014
query_id: Q014
type: wiki_page
lane: wiki
intent: "navigator-auth as OAuth2 authorization server (auth code, device, client credentials) — candidate \"gateway\" for non-Entra clients."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-014 — navigator-auth is a full OAuth2 AS (PKCE, client_credentials, device grant, introspection) — a viable token issuer for non-Entra clients, but not one Power BI's native OData connector can use

## Summary

../navigator-auth/documentation/oauth.md documents navigator-auth as a production OAuth2 Authorization Server: Authorization Code + PKCE (S256 only, required for public clients), refresh-token rotation with reuse detection, `client_credentials` (2LO, token `aud=app`), RFC 8628 Device Authorization Grant, RFC 7009 revocation, RFC 7662 introspection (confidential clients, same-client-only by default), consent grants, and scope↔ABAC composition (`@scope_required`, `Policy.scopes`; effective permission = granted scopes ∩ ABAC). Endpoints live under `/oauth2/*` (`authorize`, `token`, `introspect`, `device_authorization`, `device`, `revoke`, `userinfo`, `grants`). Access tokens are JWTs, 1 h default (`OAUTH_ACCESS_TOKEN_TTL`); refresh 30 d sliding / 90 d absolute. Client storage is `memory|redis|postgres` (`OAUTH2_CLIENT_STORAGE`). On the resource side, `APIKeyAuth`'s bearer branch already accepts these access tokens, propagating `scopes`, `client_id`, `token_type` and checking `jti` revocation per request (TASK-029). This makes navigator-auth a natural "gateway" issuer for external (non-Entra) clients: per-client `client_credentials`, or device/auth-code for users. The limit is on the Power BI side: the native OData connector only offers Anonymous / Basic / Web API key / Organizational account (Entra), so navigator-auth-issued bearers are usable by Power BI only through a custom connector or by presenting a long-lived secret through the Web API/Basic slot.

## Citations

- path: `../navigator-auth/documentation/oauth.md`
  wiki_page_id: `navauth::file:documentation/oauth.md`
  excerpt: |
    `navigator-auth` provides a production-grade OAuth2 Authorization Server supporting
    Three-Legged (3LO) Authorization Code flow with PKCE, refresh token rotation,
    per-app consent grants, RFC 7009 token revocation, ABAC scope composition,
    RFC 7662 Token Introspection, and RFC 8628 Device Authorization Grant.

- path: `../navigator-auth/documentation/oauth.md`
  wiki_page_id: `navauth::file:documentation/oauth.md`
  excerpt: |
    | `/oauth2/authorize` | GET | Start Authorization Code flow (login + consent). |
    | `/oauth2/token` | POST | Exchange code → tokens; refresh; client_credentials; device_code poll. |
    | `/oauth2/introspect` | POST | **RFC 7662** token introspection (confidential clients only). |
    | `/oauth2/device_authorization` | POST | **RFC 8628** device authorization request. |

- path: `../navigator-auth/documentation/oauth.md`
  wiki_page_id: `navauth::file:documentation/oauth.md`
  excerpt: |
    ### Client Credentials Flow (2LO)
    For machine-to-machine communication (daemons, batch jobs).  Token has `aud=app`.
    grant_type=client_credentials
    &client_id=<your_client_uid>
    &client_secret=<secret>
    &scope=default

- path: `../navigator-auth/documentation/oauth.md`
  wiki_page_id: `navauth::file:documentation/oauth.md`
  excerpt: |
    | `OAUTH_ACCESS_TOKEN_TTL` | 3600 s (1 h) | Access token lifetime. |
    | `OAUTH_REFRESH_TOKEN_TTL` | 2 592 000 s (30 d) | Sliding refresh token TTL. |
    | `OAUTH_REFRESH_ABSOLUTE_TTL` | 7 776 000 s (90 d) | Hard-stop; never extended. |

- path: `../navigator-auth/documentation/oauth.md`
  wiki_page_id: `navauth::file:documentation/oauth.md`
  excerpt: |
    Effective permission = `granted_scopes ∩ user_ABAC`.
    - **Scope ceiling:** even if an ABAC policy allows an action, the request is denied
      if the token does not carry the required scope.

- path: `../navigator-auth/documentation/oauth.md`
  wiki_page_id: `navauth::file:documentation/oauth.md`
  excerpt: |
    | `client_id` | `str` | **Public opaque uid** — used on the wire, in JWT claims, and in all API responses. |
    | `tenant_id` | `int` \| `None` | Owning `auth.clients.client_id` tenant FK. |

- path: `../navigator-auth/sdd/tasks/completed/TASK-029-idp-audience-resource-server.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-029-idp-audience-resource-server.md`
  score: 0.02
  excerpt: |
    - `APIKeyAuth` (resource server, `backends/api.py`): after decoding the JWT, copy into
      `userinfo`: `scopes = payload.get('scope','').split()`,
      `client_id = payload.get('client_id')` (the public `client_uid`),
      `token_type = payload.get('aud','user')`.
    - Per-request `jti` revocation check ... 401 if revoked.

- path: `../navigator-auth/wiki/oauth2/resource-introspection.md`
  wiki_page_id: `navauth::file:wiki/oauth2/resource-introspection.md`
  score: 0.42
  excerpt: |
    A public PKCE client obtains a user access token for resource R. R, a separately
    registered confidential client, validates that token at `POST /oauth2/introspect` with
    its own credentials. Disabled by default.
    ...
    OAUTH_INTROSPECTION_RESOURCES='[{"client_uid": "rs_client", "tenant_id": 1, "resource": "https://mcp.example.com/"}]'

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 3782-3833
  symbol: `Oauth2Provider._authorized_resource`
  wiki_page_id: `navauth::sym:navigator_auth/backends/oauth2/backend.py#Oauth2Provider._authorized_resource`
  excerpt: |
    Return the exact registered resource only after tenant, token and audience checks.

## Notes

- navigator-auth OAuth clients carry a `tenant_id` (`auth.clients.client_id` FK) — a ready-made "client" axis for external customers, distinct from QuerySource's schema tenants (FW-007). Mapping between the two is undefined today.
- A client_credentials token has no user (`aud=app`); QuerySource row filters (`user_filter_options`) that reference user attributes would deny it unless the principal mapping supplies them (FW-009).
- "Gateway" options grounded in what exists: (a) navigator-auth AS issues tokens, QuerySource validates locally (shared key / `/oauth2/jwks`) or via RFC 7662 introspection with `OAUTH_INTROSPECTION_RESOURCES` (FEAT-142, RFC 8707 resource indicators); (b) token exchange Entra → Navigator session (FW-018). Neither is reachable from Power BI's built-in credential kinds without a custom connector.
- The wiki page is truncated in §15 (device grant config); DCR and `/oauth2/jwks` are documented in metadata.py (FW-015), not here.
- [cross-lane: type=web, intent=can OData.Feed / Power BI Service use a non-Entra OAuth2 authorization server (authorization_uri pointing outside login.microsoftonline.com) without a custom connector]
- [cross-lane: type=read, intent=../navigator-auth/sdd/specs/oauth2-3lo-implementation.spec.md and wiki/oauth2/*.md for signing algorithm (HS256 vs RS256) of access tokens, which decides local validation vs introspection]
