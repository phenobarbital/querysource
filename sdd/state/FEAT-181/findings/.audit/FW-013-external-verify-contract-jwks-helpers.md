---
id: FW-013
query_id: Q013
type: wiki_page
lane: wiki
intent: "ExternalAuth.verify_external_token contract + shared JWT/JWKS helpers."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-013 — ExternalAuth._verify_jwt is the reusable JWKS verifier (aud/iss lists, tenant-aware) for an Entra resource-server check

## Summary

TASK-048 (FEAT-096, completed 2026-09-04) added to `ExternalAuth` (../navigator-auth/navigator_auth/backends/external.py): the abstract `verify_external_token(token, token_type="Bearer", id_token=None) -> tuple[dict, TokenResponse]` (L1462-1498, default raises `NotImplementedError` so callers can answer 400 "unsupported provider" vs 401 "bad token"), the shared `_verify_jwt(token, *, audience, issuer, jwks_url=None, tenant_id=None, leeway=30) -> dict` (L1500-1565) and `_require_verified_email`. `_verify_jwt` fetches the signing key through `jwksutils.get_public_key` off the event loop (the backend's `ThreadPoolExecutor`, because the JWKS fetch uses blocking `requests`), decodes RS256/384/512 with PyJWT, accepts `aud` and `iss` as a single value or an iterable (issuer checked manually), and raises `InvalidAuth` with reason codes `bad_signature` / `wrong_audience` / `wrong_issuer` / `expired` (set `EXCHANGE_REASONS`). `jwksutils` resolves the JWKS by tenant/OIDC discovery or an explicit `jwks_url`, with a per-process `lru_cache`. This helper is exactly what brief §4.3 step 5 needs (signature via JWKS, `aud`, `iss`/`tid`), provided the caller supplies the API's own audience.

## Citations

- path: `../navigator-auth/sdd/tasks/completed/TASK-048-external-verify-abstract.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-048-external-verify-abstract.md`
  score: 0.19
  excerpt: |
    - `ExternalAuth._verify_jwt(token, *, audience, issuer, jwks_url=None,
      tenant_id=None, leeway=30)`: fetches the signing key via
      `jwksutils.get_public_key` off the event loop (this backend's
      `ThreadPoolExecutor`), decodes with PyJWT (RS256/384/512), and checks
      `aud`/`iss` (each accepting a single value or an iterable of accepted
      values — `iss` is verified manually since PyJWT's built-in check only
      accepts one issuer string). Raises `InvalidAuth` with a reason code
      (`bad_signature`, `wrong_audience`, `wrong_issuer`, `expired`).

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1462-1498
  symbol: `ExternalAuth.verify_external_token`
  wiki_page_id: `navauth::sym:navigator_auth/backends/external.py#ExternalAuth.verify_external_token`
  excerpt: |
    """Verify a provider-issued token was minted for THIS client and is
    live; return (raw userinfo, normalized TokenResponse with
    provider_user_id, expires_at, id_token)."""

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1500-1565
  symbol: `ExternalAuth._verify_jwt`
  wiki_page_id: `navauth::sym:navigator_auth/backends/external.py#ExternalAuth._verify_jwt`
  score: 0.49
  excerpt: |
    Decode and verify a provider JWT (id_token or JWT-shaped access ...

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  symbol: `get_public_key`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-048-external-verify-abstract.md`
  excerpt: |
    - `jwksutils.get_jwks`/`get_jwk`/`get_public_key` gained an explicit
      `jwks_url` kwarg (used verbatim, skipping OIDC discovery — Google's
      static certs endpoint) while keeping tenant/discovery resolution and
      the per-process `lru_cache` for Azure/ADFS unchanged.

- path: `../navigator-auth/sdd/tasks/completed/TASK-048-external-verify-abstract.md`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-048-external-verify-abstract.md`
  excerpt: |
    ### Key Constraints
    - Backends are process-wide singletons: no per-request state on `self`.
    - JWKS fetch is blocking `requests` in `jwksutils`; call it via
      `asyncio.get_running_loop().run_in_executor(self.executor, ...)`
    - Never log the token; log only `kid`, `iss`, `aud` and the reason code.

- path: `../navigator-auth/tests/test_external_verify_helpers.py`
  wiki_page_id: `navauth::file:sdd/tasks/completed/TASK-048-external-verify-abstract.md`
  excerpt: |
    12 tests: ok / bad-signature / wrong-audience / wrong-issuer / expired / audience-list, _require_verified_email branches, NotImplementedError default, explicit jwks_url path

## Notes

- The task header still says "Status: pending" although the file is under `tasks/completed/` and has a Completion Note dated 2026-09-04; treat it as done.
- `_verify_jwt` is an instance method of a backend (needs `self.executor`); using it from QuerySource means going through the loaded `AzureAuth` instance (`request.app["auth"].backends[...]`) or a new public navigator-auth entry point — calling a private method across packages is a design smell the proposal should address.
- JWKS caching is a per-process `lru_cache` with no visible TTL in the wiki; Entra key rotation behaviour (unknown `kid` → refetch) was not shown.
- JWKS fetch uses `requests` in a thread — navigator-auth's own code, but note QuerySource's convention forbids `requests` in new code, so a QuerySource-side verifier must not copy that pattern.
- [cross-lane: type=read, intent=../navigator-auth/navigator_auth/backends/jwksutils.py — cache invalidation on unknown kid, v1 vs v2 discovery URL]
- [cross-lane: type=read, intent=../navigator-auth/navigator_auth/backends/external.py L1500-1565 — exact _verify_jwt body]
