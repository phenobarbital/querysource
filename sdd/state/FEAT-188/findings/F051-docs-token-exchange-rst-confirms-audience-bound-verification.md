---
id: F051
query_id: "Q063"
type: read
intent: "Token exchange doc."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-012]
---

# F051 — docs/token_exchange.rst confirms audience-bound verification and the weaker Azure access-token path

## Summary

The doc describes the same contract as FN-011: `POST /api/v1/login` + `X-Auth-Method: TokenExchangeAuth`, providers from `TOKEN_EXCHANGE_PROVIDERS` (default azure, google, github), a response identical to a Basic login plus `auth_origin` and `external_expires_at`, and a generic 401 `Invalid Credentials`. It states explicitly that the Azure access-token-only path requires `aud` in {`AZURE_ADFS_CLIENT_ID`, Graph} and `appid`/`azp == AZURE_ADFS_CLIENT_ID`, and that a signature failure is tolerated once those match and Graph `/me` succeeds. Users are never auto-provisioned; credentials go to the Identity Vault (`auth.user_identities`).

## Citations

- path: `../navigator-auth/docs/token_exchange.rst`
  lines: 20-29
  symbol: `Request`
  excerpt: |
       POST /api/v1/login
       X-Auth-Method: TokenExchangeAuth
       Content-Type: application/json

       {
         "provider": "azure",
         "token": "<provider access token>",
         "token_type": "Bearer",
         "id_token": "<provider id_token, optional depending on provider>"
       }

- path: `../navigator-auth/docs/token_exchange.rst`
  lines: 31-37
  symbol: `Request fields`
  excerpt: |
    - ``provider`` — one of the values configured in ``TOKEN_EXCHANGE_PROVIDERS``
      (default ``azure``, ``google``, ``github``); it must also be a loaded,
      configured backend.
    - ``token`` — the provider's access token. For Google, a JWT-shaped ``token``
      with no separate ``id_token`` is treated as an id_token-only exchange.
    - ``id_token`` — optional. Azure and Google use it (when present) for a
      fully signature-verified audience check; GitHub ignores it (it has none).

- path: `../navigator-auth/docs/token_exchange.rst`
  lines: 77-85
  symbol: `Audience-bound verification (Azure)`
  excerpt: |
    - **Azure** — prefers the ``id_token`` (JWKS-verified signature, ``aud`` ==
      ``AZURE_ADFS_CLIENT_ID``, ``iss`` matches the configured tenant). Without
      an ``id_token``, the access token must still carry ``aud`` in
      ``{AZURE_ADFS_CLIENT_ID, "https://graph.microsoft.com",
      "00000003-0000-0000-c000-000000000000"}`` **and** ``appid``/``azp`` equal
      to ``AZURE_ADFS_CLIENT_ID``. This access-token-only path is weaker (Graph
      tokens are not meant for third-party signature validation), so a
      signature-verification failure is tolerated once ``appid``/``aud`` match
      and the subsequent Graph ``/me`` call succeeds.

- path: `../navigator-auth/docs/token_exchange.rst`
  lines: 98-104
  symbol: `User resolution`
  excerpt: |
    The exchanged token must map to an **existing** ``auth.users`` row:

    1. The stable ``(provider, provider_user_id)`` link, if a previous exchange
       or identity-link flow already recorded one, wins.
    2. Otherwise the provider's verified e-mail is looked up directly.
    3. If neither resolves a user, the exchange fails with ``401`` — a new user
       is **never** created, regardless of the ``AUTH_MISSING_ACCOUNT`` setting.

- path: `../navigator-auth/docs/token_exchange.rst`
  lines: 111-117
  symbol: `Session lifetime cap`
  excerpt: |
    - When the provider reports an expiry, the cap is
      ``min(SESSION_TIMEOUT, external_token_expires_at - now)``.
    - When it doesn't (e.g. a classic GitHub OAuth token, which never expires),
      the cap falls back to ``TOKEN_EXCHANGE_MAX_TTL`` (defaults to
      ``SESSION_TIMEOUT``).
    - If the resulting cap is under 60 seconds, the exchange fails with ``401``
      (the external token is treated as effectively expired).

## Notes

- The doc says `appid`/`azp` must equal `AZURE_ADFS_CLIENT_ID`; the code is slightly wider (`AZURE_TRUSTED_APPIDS` is also accepted — FN-001), so the doc is marginally stale there.
