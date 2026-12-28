---
id: FW-015
query_id: Q015
type: wiki_page
lane: wiki
intent: "OAuth2 discovery documents (RFC 8414 / RFC 9728 protected-resource metadata)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-015 — Pure builders for RFC 8414 / RFC 9728 documents exist and are meant to be imported by external resource servers

## Summary

../navigator-auth/navigator_auth/backends/oauth2/metadata.py (FEAT-095 TASK-039) holds I/O-free builders: `build_as_metadata(issuer, *, dcr_enabled, jwks, grant_types, scopes, paths=None)` (L81-155, RFC 8414) and `build_protected_resource_metadata(resource, auth_servers, scopes)` (L158-185, RFC 9728), plus constants `WELL_KNOWN_AS_PATH = "/.well-known/oauth-authorization-server"`, `WELL_KNOWN_PRM_PATH = "/.well-known/oauth-protected-resource"` and `DEFAULT_ENDPOINT_PATHS` (including `jwks_uri: /oauth2/jwks`, `registration_endpoint: /oauth2/register`). The module docstring states that `build_protected_resource_metadata` is "deliberately importable standalone" so external resource servers serve their own RFC 9728 document pointing back at the AS — QuerySource's OData root could do exactly that for navigator-auth-issued tokens. The matching 401 challenge is `AuthHandler.bearer_challenge` (FW-017): `WWW-Authenticate: Bearer resource_metadata="{issuer}/.well-known/oauth-protected-resource"`. That is the MCP/Claude-connector discovery convention; it is NOT the `Bearer authorization_uri=https://login.microsoftonline.com/<tenant>/oauth2/authorize` challenge that Power Query requires (brief §4.3), so the OData endpoint needs its own challenge for the Entra path.

## Citations

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 158-185
  symbol: `build_protected_resource_metadata`
  wiki_page_id: `navauth::sym:navigator_auth/backends/oauth2/metadata.py#build_protected_resource_metadata`
  score: 0.02
  excerpt: |
    metadata: dict = {
        "resource": resource.rstrip("/"),
        "authorization_servers": [s.rstrip("/") for s in auth_servers],
        "bearer_methods_supported": ["header"],
    }
    if scopes:
        metadata["scopes_supported"] = list(scopes)
    return metadata

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  lines: 81-155
  symbol: `build_as_metadata`
  wiki_page_id: `navauth::sym:navigator_auth/backends/oauth2/metadata.py#build_as_metadata`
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
  symbol: `DEFAULT_ENDPOINT_PATHS`
  wiki_page_id: `navauth::file:navigator_auth/backends/oauth2/metadata.py`
  excerpt: |
    WELL_KNOWN_AS_PATH: str = "/.well-known/oauth-authorization-server"
    WELL_KNOWN_PRM_PATH: str = "/.well-known/oauth-protected-resource"
    DEFAULT_ENDPOINT_PATHS: dict = {
        "authorization_endpoint": "/oauth2/authorize",
        "token_endpoint": "/oauth2/token",
        "introspection_endpoint": "/oauth2/introspect",
        "device_authorization_endpoint": "/oauth2/device_authorization",
        "jwks_uri": "/oauth2/jwks",
    }

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  wiki_page_id: `navauth::file:navigator_auth/backends/oauth2/metadata.py`
  excerpt: |
    ``build_protected_resource_metadata`` is deliberately importable standalone:
    external resource servers (the ai-parrot MCP mounts, spec D6) serve *their own*
    RFC 9728 document pointing back at this authorization server, and consume this
    builder to do it

- path: `../navigator-auth/navigator_auth/backends/oauth2/metadata.py`
  symbol: `DEFAULT_GRANT_TYPES_SUPPORTED`
  wiki_page_id: `navauth::file:navigator_auth/backends/oauth2/metadata.py`
  excerpt: |
    TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED: list = ["client_secret_post", "client_secret_basic", "none"]
    DEFAULT_GRANT_TYPES_SUPPORTED: list = [
        "authorization_code", "refresh_token", "client_credentials",
        "urn:ietf:params:oauth:grant-type:device_code",
    ]

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 332-383
  symbol: `issuer_url`
  wiki_page_id: `navauth::sym:navigator_auth/backends/oauth2/backend.py#issuer_url`
  excerpt: |
    Resolution order:
      1. ``AUTH_ISSUER_URL`` when configured — returned verbatim (minus any trailing slash).
      2. Derived from the request: ``X-Forwarded-Proto`` (first value) is
         honoured for the scheme and ``X-Forwarded-Host`` / ``Host`` for the authority

- path: `../navigator-auth/examples/oauth2_mcp_server.py`
  lines: 168-180
  symbol: `mcp_protected_resource_metadata`
  wiki_page_id: `navauth::sym:examples/oauth2_mcp_server.py#mcp_protected_resource_metadata`
  excerpt: |
    RFC 9728 document for THIS resource server.

## Notes

- `jwks_uri` is advertised only when `jwks=True` ("Never advertise a JWK Set that carries no keys (spec §6 HS256→RS256 migration)") — implies navigator-auth access tokens may still be HS256 in some deployments, in which case a separate QuerySource process cannot validate them with a public key and must share the secret or introspect.
- The well-known documents "must live at the origin root" — relevant if the OData service is mounted under a path prefix or behind a gateway host.
- `issuer_url` enforces https and honours forwarded headers; the same host-derivation concern applies to OData `@odata.context`/nextLink URLs behind a proxy.
- [cross-lane: type=web, intent=RFC 9728 support in Power Query: none expected; confirm that OData.Feed only understands the authorization_uri challenge]
