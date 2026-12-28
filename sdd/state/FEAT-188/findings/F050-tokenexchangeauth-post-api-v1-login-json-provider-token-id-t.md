---
id: F050
query_id: "Q062"
type: read
intent: "Token-exchange backend (external bearer → Navigator session/JWT)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-011]
---

# F050 — TokenExchangeAuth: POST /api/v1/login JSON {provider, token, id_token?} -> Basic session; existing user required

## Summary

`TokenExchangeAuth(BasicAuth)` is a LOGIN backend (selected with `X-Auth-Method: TokenExchangeAuth`), not per-request validation. It accepts only a JSON body `{provider, token, token_type?, id_token?}`, requires `provider` in `TOKEN_EXCHANGE_PROVIDERS` and a loaded backend with that `_service_name`, calls that backend's `verify_external_token`, resolves an EXISTING `auth.users` row (by `(provider, provider_user_id)` link, else verified e-mail — never auto-provisions), vaults the credential, and opens a Basic session/JWT capped at `min(SESSION_TIMEOUT, external exp - now)`. Power BI cannot perform this exchange (it only replays the Entra bearer on each request), so the flow is not directly usable for the OData endpoint; it would only serve a proxy/gateway component that performs the exchange on the client's behalf.

## Citations

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 21-28
  symbol: `ExchangeRequest`
  excerpt: |
    @dataclass
    class ExchangeRequest:
        """Validated POST /api/v1/login body for X-Auth-Method: TokenExchangeAuth."""

        provider: str
        token: str
        token_type: str = "Bearer"
        id_token: Optional[str] = None

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 45-53
  symbol: `TokenExchangeAuth._resolve_provider_backend`
  excerpt: |
        def _resolve_provider_backend(self, request: web.Request, provider: str):
            """The loaded backend whose `_service_name` matches `provider`
            (e.g. 'azure' -> AzureAuth instance), or None when not loaded."""
            auth = request.app.get("auth")
            backends = getattr(auth, "backends", None) or {}
            for backend in backends.values():
                if getattr(backend, "_service_name", None) == provider:
                    return backend
            return None

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 77-86
  symbol: `TokenExchangeAuth.get_payload`
  excerpt: |
            provider = data.get("provider")
            token = data.get("token")
            if not provider or not token:
                raise AuthException(
                    "TokenExchange: missing 'provider' or 'token'", status=400
                )
            if provider not in TOKEN_EXCHANGE_PROVIDERS:
                raise AuthException(
                    f"TokenExchange: unsupported provider '{provider}'", status=400
                )

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 137-146
  symbol: `TokenExchangeAuth.authenticate`
  excerpt: |
            try:
                userinfo, ext = await provider_backend.verify_external_token(
                    req.token, token_type=req.token_type, id_token=req.id_token
                )
            except NotImplementedError as err:
                raise AuthException(
                    f"TokenExchange: provider '{req.provider}' does not support "
                    "token exchange",
                    status=400,
                ) from err

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 171-178
  symbol: `TokenExchangeAuth.authenticate`
  excerpt: |
            if user is None:
                # Never create_external_user here, regardless of
                # AUTH_MISSING_ACCOUNT (D4) — this flow requires a pre-existing
                # auth.users row, matched by verified e-mail as a fallback to
                # the stable provider_user_id link above.
                try:
                    user = await self._idp.get_user(email)
                except UserNotFound as err:

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 114-123
  symbol: `TokenExchangeAuth._cap_expiration`
  excerpt: |
        def _cap_expiration(self, token: TokenResponse) -> int:
            """`min(SESSION_TIMEOUT, expires_at - now)` when the provider
            reports an expiry; else `TOKEN_EXCHANGE_MAX_TTL` (D2, D6)."""
            if token.expires_at is not None:
                expires_at = token.expires_at
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                remaining = int((expires_at - datetime.now(timezone.utc)).total_seconds())
                return min(int(SESSION_TIMEOUT), remaining)
            return int(TOKEN_EXCHANGE_MAX_TTL)

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 205-212
  symbol: `TokenExchangeAuth.authenticate`
  excerpt: |
            extra = {
                "auth_method": "basic",
                "auth_origin": req.provider,
                "external_expires_at": (
                    ext.expires_at.isoformat() if ext.expires_at else None
                ),
                "provider_user_id": ext.provider_user_id,
            }

- path: `../navigator-auth/navigator_auth/backends/exchange.py`
  lines: 216-216
  symbol: `TokenExchangeAuth.authenticate`
  excerpt: |
            return await self.open_session(request, user, extra=extra, expiration=cap)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 681-686
  symbol: `TOKEN_EXCHANGE_MAX_TTL / TOKEN_EXCHANGE_PROVIDERS`
  excerpt: |
    TOKEN_EXCHANGE_MAX_TTL = config.getint("TOKEN_EXCHANGE_MAX_TTL", fallback=SESSION_TIMEOUT)
    # Providers eligible for X-Auth-Method: TokenExchangeAuth; each must also
    # be a loaded, exchange-capable backend (verify_external_token overridden).
    TOKEN_EXCHANGE_PROVIDERS = [
        s.strip() for s in config.get("TOKEN_EXCHANGE_PROVIDERS", fallback="azure,google,github").split(",") if s.strip()
    ]

## Notes

- Because it delegates to `AzureAuth.verify_external_token`, it inherits FN-001's audience rules: a token minted for the QuerySource App ID URI would fail here too.
- A cap under 60 s is rejected as expired (lines 197-203, not excerpted).
