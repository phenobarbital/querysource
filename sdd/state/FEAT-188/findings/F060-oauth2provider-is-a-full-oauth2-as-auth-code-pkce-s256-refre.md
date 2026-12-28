---
id: F060
query_id: "Q064"
type: grep
intent: "Follow-up: which grants Oauth2Provider actually dispatches, DCR, JWKS, introspection, and upstream IdP brokering — can it be the identity gateway for non-Entra customers."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FN-021]
---

# F060 — Oauth2Provider is a full OAuth2 AS: auth code + PKCE(S256), refresh (rotating), client_credentials, device code, DCR, introspect, revoke, userinfo, JWKS, upstream IdP

## Summary

`Oauth2Provider._dispatch_grant` handles exactly four grants: `authorization_code` (PKCE S256; mandatory for public clients via `OAUTH_REQUIRE_PKCE_PUBLIC`), `client_credentials`, `refresh_token` (rotation on by default) and the RFC 8628 device-code grant. It also registers RFC 7591 dynamic client registration (`/oauth2/register`, `OAUTH_DCR_POLICY` open|allowlist|disabled), RFC 7662 introspection, revocation, userinfo, the two discovery documents, and `/oauth2/jwks` (advertised only when `OAUTH_JWT_KEYS` configures keys; default signing alg is HS256, RS256/ES256 optional). Login at the AS can be brokered to upstream `ExternalAuth` backends (`OAUTH_UPSTREAM_IDP_BACKENDS`). The dispatcher has no RFC 8693 token-exchange grant and no JWT-bearer grant.

## Citations

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 2704-2711
  symbol: `Oauth2Provider._dispatch_grant`
  excerpt: |
            if grant_type == "authorization_code":
                return await self._handle_authorization_code(payload, request)
            elif grant_type == "client_credentials":
                return await self._handle_client_credentials(payload, request)
            elif grant_type == "refresh_token":
                return await self._handle_refresh_token(payload, request)
            elif grant_type == DEVICE_CODE_GRANT:
                return await self._handle_device_code(payload, request)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 204-204
  symbol: `DEFAULT_CLIENT_GRANT_TYPES`
  excerpt: |
    DEFAULT_CLIENT_GRANT_TYPES: tuple = ("authorization_code", "refresh_token")

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 527-533
  symbol: `Oauth2Provider.configure (DCR + JWKS routes)`
  excerpt: |
            router.add_route("POST", self.register_uri, self.register, name="nav_oauth2_register")
            app[AUTH_EXCLUDE_LIST_KEY].append(self.register_uri)

            # FEAT-095 TASK-043: JWK Set — public verification keys, unauthenticated
            # (a resource server must be able to fetch it before it holds a token).
            router.add_route("GET", self.jwks_uri, self.jwks, name="nav_oauth2_jwks")
            app[AUTH_EXCLUDE_LIST_KEY].append(self.jwks_uri)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 498-499
  symbol: `Oauth2Provider.configure (introspection)`
  excerpt: |
            router.add_route("POST", self.introspect_uri, self.introspect, name="nav_oauth2_introspect")
            app[AUTH_EXCLUDE_LIST_KEY].append(self.introspect_uri)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1109-1116
  symbol: `Oauth2Provider._jwks_enabled`
  excerpt: |
        def _jwks_enabled(self) -> bool:
            """True when a signing-key registry is configured.

            Read from configuration only: the ``jwks_uri`` must never be advertised
            without keys behind it, and this must not create a code dependency on
            the (independently shippable) JWKS module.
            """
            return bool(OAUTH_JWT_KEYS)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 332-339
  symbol: `issuer_url`
  excerpt: |
    def issuer_url(request: Optional[web.Request] = None) -> str:
        """Return the canonical OAuth2 issuer identifier for this deployment.

        RFC 8414 §2 requires the issuer to be an ``https`` URL without query or
        fragment, and RFC 8414 §3 requires the metadata document to be served at
        ``{issuer}/.well-known/oauth-authorization-server``.  ``AUTH_TOKEN_ISSUER``
        (``urn:Navigator``) is a URN and cannot serve that role, hence the separate
        ``AUTH_ISSUER_URL`` setting.

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1043-1043
  symbol: `OAUTH_DCR_POLICY`
  excerpt: |
    OAUTH_DCR_POLICY = config.get("OAUTH_DCR_POLICY", fallback="open")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 1096-1096
  symbol: `OAUTH_JWT_SIGNING_ALG`
  excerpt: |
    OAUTH_JWT_SIGNING_ALG = config.get("OAUTH_JWT_SIGNING_ALG", fallback="HS256")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 930-930
  symbol: `OAUTH_REQUIRE_PKCE_PUBLIC`
  excerpt: |
    OAUTH_REQUIRE_PKCE_PUBLIC = config.getboolean("OAUTH_REQUIRE_PKCE_PUBLIC", fallback=True)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 927-927
  symbol: `OAUTH_REFRESH_ROTATION`
  excerpt: |
    OAUTH_REFRESH_ROTATION = config.getboolean("OAUTH_REFRESH_ROTATION", fallback=True)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 907-907
  symbol: `OAUTH_ACCESS_TOKEN_TTL`
  excerpt: |
    OAUTH_ACCESS_TOKEN_TTL = config.getint("OAUTH_ACCESS_TOKEN_TTL", fallback=3600)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 921-921
  symbol: `OAUTH_REFRESH_TOKEN_TTL`
  excerpt: |
    OAUTH_REFRESH_TOKEN_TTL = config.getint("OAUTH_REFRESH_TOKEN_TTL", fallback=2592000)

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 964-964
  symbol: `OAUTH_SCOPES`
  excerpt: |
    OAUTH_SCOPES: list[str] = [s.strip() for s in _oauth_scopes_raw.split(",") if s.strip()]

## Notes

- Verdict for 'gateway for customers outside Entra ID': on the SERVER side navigator-auth can be the identity gateway — it issues its own access tokens (validated by the main middleware, FN-020), federates login to upstream IdP backends, supports machine clients per tenant (FN-015) and device flow (FN-014). The open constraint is the CLIENT: per the brief the native Power BI OData connector cannot run a non-Microsoft OAuth2 flow, so this path needs a custom connector (+ gateway for refresh) or another client, whereas API keys work natively.
- Access tokens default to 3600 s; refresh 30 days sliding (`OAUTH_REFRESH_TOKEN_TTL`) with a 90-day absolute cap (`OAUTH_REFRESH_ABSOLUTE_TTL`, conf.py:924).
- Handler line anchors from grep (bodies not read): `register` 1799, `authorize` 1915, `_handle_authorization_code` 2742, `_handle_refresh_token` 3220, `_handle_device_code` 3409, `userinfo` 3552, `revoke` 3659, `introspect` 3835, `device_authorization` 4087, `jwks` 1406.
