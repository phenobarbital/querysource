---
id: F052
query_id: "Q064"
type: read
intent: "OAuth2 AS metadata endpoints (RFC 8414/9728)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-013]
---

# F052 — navigator-auth ships RFC 8414 AS metadata + RFC 9728 protected-resource metadata builders

## Summary

`backends/oauth2/metadata.py` holds pure builders. `build_as_metadata` produces the RFC 8414 document (issuer, `/oauth2/authorize`, `/oauth2/token`, introspection, revocation, device authorization, userinfo, `response_types_supported: [code]`, `code_challenge_methods_supported: [S256]`, token endpoint auth methods `client_secret_post|client_secret_basic|none`, optional `registration_endpoint` when DCR is on and `jwks_uri` when signing keys exist). `build_protected_resource_metadata(resource, auth_servers, scopes)` produces the RFC 9728 document and is designed to be imported standalone by a resource server. Grants advertised: `authorization_code`, `refresh_token`, `client_credentials`, device code. `Oauth2Provider` serves both documents at the origin root and under `/oauth2`, all on the auth exclude list.

## Citations

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 42-43
  symbol: `WELL_KNOWN_AS_PATH / WELL_KNOWN_PRM_PATH`
  excerpt: |
    WELL_KNOWN_AS_PATH: str = "/.well-known/oauth-authorization-server"
    WELL_KNOWN_PRM_PATH: str = "/.well-known/oauth-protected-resource"

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 46-55
  symbol: `DEFAULT_ENDPOINT_PATHS`
  excerpt: |
    DEFAULT_ENDPOINT_PATHS: dict = {
        "authorization_endpoint": "/oauth2/authorize",
        "token_endpoint": "/oauth2/token",
        "registration_endpoint": "/oauth2/register",
        "introspection_endpoint": "/oauth2/introspect",
        "revocation_endpoint": "/oauth2/revoke",
        "device_authorization_endpoint": "/oauth2/device_authorization",
        "userinfo_endpoint": "/oauth2/userinfo",
        "jwks_uri": "/oauth2/jwks",
    }

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 58-65
  symbol: `CODE_CHALLENGE_METHODS_SUPPORTED / TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED`
  excerpt: |
    CODE_CHALLENGE_METHODS_SUPPORTED: list = ["S256"]

    #: Client authentication methods accepted at token/introspect/revoke.
    TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED: list = [
        "client_secret_post",
        "client_secret_basic",
        "none",
    ]

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 68-73
  symbol: `DEFAULT_GRANT_TYPES_SUPPORTED`
  excerpt: |
    DEFAULT_GRANT_TYPES_SUPPORTED: list = [
        "authorization_code",
        "refresh_token",
        "client_credentials",
        "urn:ietf:params:oauth:grant-type:device_code",
    ]

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 81-89
  symbol: `build_as_metadata`
  excerpt: |
    def build_as_metadata(
        issuer: str,
        *,
        dcr_enabled: bool,
        jwks: bool,
        grant_types: list,
        scopes: list,
        paths: Optional[dict] = None,
    ) -> dict:

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 142-149
  symbol: `build_as_metadata`
  excerpt: |
        if dcr_enabled:
            metadata["registration_endpoint"] = _endpoint(
                issuer, ep["registration_endpoint"]
            )

        # Conditional: asymmetric signing (FEAT-095 Module 6).
        if jwks:
            metadata["jwks_uri"] = _endpoint(issuer, ep["jwks_uri"])

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 158-162
  symbol: `build_protected_resource_metadata`
  excerpt: |
    def build_protected_resource_metadata(
        resource: str,
        auth_servers: list,
        scopes: list,
    ) -> dict:

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 178-185
  symbol: `build_protected_resource_metadata`
  excerpt: |
        metadata: dict = {
            "resource": resource.rstrip("/"),
            "authorization_servers": [s.rstrip("/") for s in auth_servers],
            "bearer_methods_supported": ["header"],
        }
        if scopes:
            metadata["scopes_supported"] = list(scopes)
        return metadata

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 516-523
  symbol: `Oauth2Provider.configure (discovery routes)`
  excerpt: |
            for path, handler, name in (
                (self.as_metadata_uri, self.as_metadata, "nav_oauth2_as_metadata"),
                (self.prm_metadata_uri, self.protected_resource_metadata, "nav_oauth2_prm_metadata"),
                (f"/oauth2{self.as_metadata_uri}", self.as_metadata, "nav_oauth2_as_metadata_alias"),
                (f"/oauth2{self.prm_metadata_uri}", self.protected_resource_metadata, "nav_oauth2_prm_metadata_alias"),
            ):
                router.add_route("GET", path, handler, name=name)
                app[AUTH_EXCLUDE_LIST_KEY].append(path)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1136-1145
  symbol: `Oauth2Provider._build_metadata_documents`
  excerpt: |
                "as": build_as_metadata(
                    issuer,
                    dcr_enabled=self._dcr_enabled(),
                    jwks=self._jwks_enabled(),
                    grant_types=DEFAULT_GRANT_TYPES_SUPPORTED,
                    scopes=OAUTH_SCOPES,
                ),
                "prm": build_protected_resource_metadata(
                    resource=issuer,
                    auth_servers=[issuer],

## Notes

- The PRM document built by the provider uses `resource=issuer` and `auth_servers=[issuer]` (backend.py:1143-1147): navigator-auth describes itself as both AS and resource. A QuerySource OData resource with its own identifier would call `build_protected_resource_metadata` directly.
- This discovery is the MCP-style `resource_metadata` flow. Per the brief, Power BI's built-in OData AAD flow needs `authorization_uri` pointing at Entra instead, so this machinery helps a custom-connector/gateway path, not the native 'Organizational account' path. [cross-lane: type=web_research, intent=does Power Query's AAD discovery accept an authorization_uri that is not login.microsoftonline.com (a third-party OAuth2 AS)]
