---
id: FW-018
query_id: Q018
type: wiki_query
lane: wiki
intent: "Token exchange (external IdP token → Navigator session) and multi-tenant Azure config."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-018 — FEAT-096 TokenExchangeAuth trades a provider bearer for a Basic session; multi-tenant issuers are supported via tid, but the flow is login-shaped, not per-request

## Summary

../navigator-auth/sdd/specs/external-token-exchange.spec.md (FEAT-096, approved, target 0.25.0) and `TokenExchangeAuth(BasicAuth)` (../navigator-auth/navigator_auth/backends/exchange.py L31-216) implement `POST /api/v1/login` with `X-Auth-Method: TokenExchange` and JSON body `{provider, token, token_type?, id_token?}` for azure/google/github. It delegates to the provider backend's `verify_external_token` (audience-bound), maps to an EXISTING `auth.users` row only (linked identity first, verified e-mail second; never provisions, even with `AUTH_MISSING_ACCOUNT="create"`), vaults the provider credential, and opens a session through `BasicAuth.open_session` with `auth_method: "basic"`, `auth_origin: "<provider>"`, lifetime capped at the external token's `expires_at` (or `TOKEN_EXCHANGE_MAX_TTL`). Multi-tenant Azure: `AZURE_ADFS_TENANT_ID` may be a GUID or `common`/`organizations`/`consumers`; in the alias case `_accepted_id_token_issuers` builds the accepted issuers and JWKS tenant from the token's own `tid` — i.e. ANY tenant's token is accepted issuer-wise, with no tenant allow-list visible in the wiki. For FEAT-181 this flow is a building block for a browser/SDK client that can call `/api/v1/login`, but Power BI's connector cannot perform a two-step exchange: it sends the Entra access token directly on every OData request, so validation must be per-request and stateless. What transfers is the policy: audience-bound verification, existing-user-only mapping, and the `tid`-based issuer handling.

## Citations

- path: `../navigator-auth/sdd/specs/external-token-exchange.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/external-token-exchange.spec.md`
  score: 0.69
  excerpt: |
    - One login method, `X-Auth-Method: TokenExchange`, accepting `{provider, token,
      token_type?, id_token?}` for `azure`, `google`, `github`.
    - **Audience-bound verification** with the provider: reject tokens not issued to
      this deployment's client id.
    - Map to an **existing** `auth.users` row only (linked identity first, verified
      e-mail second). Never provision accounts (D4).

- path: `../navigator-auth/sdd/specs/external-token-exchange.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/external-token-exchange.spec.md`
  excerpt: |
    - **Cap** internal JWT/session lifetime at the external token `expires_at`;
      when the provider reports no expiry, cap at `TOKEN_EXCHANGE_MAX_TTL`
      (default = `SESSION_TIMEOUT`) (D2, D6).
    - Store the external credential **only in the identity vault** ... Nothing raw in the Redis session.

- path: `../navigator-auth/sdd/specs/external-token-exchange.spec.md`
  wiki_page_id: `navauth::file:sdd/specs/external-token-exchange.spec.md`
  excerpt: |
    The only shortcut today is `AzureAuth.check_credentials`
    (`navigator_auth/backends/azure.py:392`): Azure-only, never checks that the token
    was minted for *this* application (any Graph token from any app logs the user in)

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 31-216
  symbol: `TokenExchangeAuth`
  wiki_page_id: `navauth::sym:navigator_auth/backends/exchange.py#TokenExchangeAuth`
  excerpt: |
    """Verifies the provider token through the matching provider backend's
    ``verify_external_token``, resolves an **existing** ``auth.users`` row
    (never provisions one — D4), vaults the credential, and opens a Basic
    session (``BasicAuth.open_session``, TASK-046) capped at the external
    token's own lifetime (D2, D6)."""
    _service_name: str = "token_exchange"

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  symbol: `TokenExchangeAuth._resolve_provider_backend`
  wiki_page_id: `navauth::file:navigator_auth/backends/exchange.py`
  score: 0.32
  excerpt: |
    auth = request.app.get("auth")
    backends = getattr(auth, "backends", None) or {}
    for backend in backends.values():
        if getattr(backend, "_service_name", None) == provider:
            return backend

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 522-536
  symbol: `AzureAuth._accepted_id_token_issuers`
  wiki_page_id: `navauth::sym:navigator_auth/backends/azure.py#AzureAuth._accepted_id_token_issuers`
  score: 1
  excerpt: |
    """AZURE_ADFS_TENANT_ID may be a real tenant GUID, or the multi-tenant
    aliases `common`/`organizations`/`consumers` — in the latter case
    the accepted issuer is built from the token's own `tid` claim."""

- path: `../navigator-auth/sdd/tasks/completed/TASK-052-token-exchange-backend.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-052-token-exchange-backend.md`
  score: 1
  excerpt: |
    TASK-052: `TokenExchangeAuth` backend, config and login wiring

- path: `../navigator-auth/sdd/tasks/completed/TASK-053-exchange-integration-docs.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-053-exchange-integration-docs.md`
  score: 0.29
  excerpt: |
    TASK-053: End-to-end exchange tests, docs and version bump

- path: `../navigator-auth/sdd/proposals/external-token-exchange.proposal.md`
  wiki_page_id: `navauth::file:sdd/proposals/external-token-exchange.proposal.md`
  score: 0.46
  excerpt: |
    Feature Proposal: External Token Exchange (Provider Bearer → Basic Session) — decisions D1–D10

- path: `../navigator-auth/tests/test_token_exchange_integration.py`
  symbol: `test_exchange_end_to_end_azure`
  wiki_page_id: `navauth::sym:tests/test_token_exchange_integration.py#test_exchange_end_to_end_azure`
  score: 0.35
  excerpt: |
    (end-to-end Azure exchange test)

- path: `../navigator-auth/navigator_auth/backends/adfs.py`
  wiki_page_id: `navauth::file:navigator_auth/backends/adfs.py`
  score: 0.14
  excerpt: |
    ADFSAuth. (separate backend; existing JWKS-based decode at adfs.py:254 per TASK-048)

## Notes

- The spec text says header value `TokenExchange`; the implementation docstring says `X-Auth-Method: TokenExchangeAuth`. Unresolved naming discrepancy in the wiki.
- Multi-tenant gap for the brief's "App multi-tenant with tid → client mapping": issuer acceptance exists, but nothing maps `tid` to a client/tenant or restricts which tenants are allowed; with `common`/`organizations` every Entra tenant passes the issuer check. A `tid` allow-list / `tid` → QuerySource tenant map is new work and a security requirement.
- B2B guest path: a guest in the provider's tenant gets tokens with the home `tid` = the provider's tenant (resource tenant), so single-tenant config would suffice — but the user must exist in `auth.users` (existing-user-only rule, D4) if the same mapping policy is kept; the brief says QuerySource identifies the client, not the end user, so per-user provisioning may be undesirable. Design decision needed.
- "Gateway" idea grounded here: a small gateway/broker could accept the Entra token, run the exchange once and call QuerySource with a Navigator session/JWT — but sessions are capped at the Entra token lifetime (~1 h) and the gateway itself needs the per-request verifier anyway.
- The spec page is truncated in the Integration Points table; Modules, ACs and D1–D10 text were not fully seen.
- [cross-lane: type=read, intent=../navigator-auth/sdd/proposals/external-token-exchange.proposal.md — decisions D1–D10 verbatim]
- [cross-lane: type=web, intent=for a B2B guest, which tid/iss/aud does Power BI Service put in the token when the dataset credential targets the provider tenant's App ID URI]
