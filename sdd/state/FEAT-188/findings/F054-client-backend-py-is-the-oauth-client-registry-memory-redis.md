---
id: F054
query_id: "Q066"
type: read
intent: "Client-credentials backend (machine clients for external customers)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-015]
---

# F054 — client_backend.py is the OAuth client REGISTRY (memory/Redis/Postgres) with an owning tenant; the client_credentials grant is in backend.py

## Summary

`client_backend.py` is not a grant implementation: it defines `ClientStorage` and three stores. `PostgresClientStorage` reads `auth.oauth_clients`, where `client_uid` is the public OAuth `client_id`, `oauth_client_id` the surrogate PK and `client_id` the OWNING TENANT (mapped to `OAuthClient.tenant_id`, i.e. `auth.clients.client_id`). `OAuthClient` carries `client_type`, `default_scopes`, `allowed_grant_types`, `registration_source` (`static`|`dcr`) and `enforce_access_gate`. The `client_credentials` grant itself is `Oauth2Provider._handle_client_credentials`: confidential clients only, secret verified, the grant must be explicitly registered (never for DCR clients), scopes bounded by the registration.

## Citations

- path: `../navigator-auth/navigator_auth/backends/oauth2/client_backend.py`
  lines: 178-184
  symbol: `PostgresClientStorage`
  excerpt: |
    class PostgresClientStorage(ClientStorage):
        """Storage using the OAuth2 registration model in Postgres (via asyncdb).

        OAuth2 registrations live in ``auth.oauth_clients``. Its ``client_uid``
        is the public OAuth identifier, ``oauth_client_id`` is the registration
        primary key, and ``client_id`` is the owning tenant key.
        """

- path: `../navigator-auth/navigator_auth/backends/oauth2/client_backend.py`
  lines: 210-219
  symbol: `PostgresClientStorage._get_client_db`
  excerpt: |
                    # Map DB columns to OAuthClient fields:
                    #   DB oauth_client_id (int PK) -> client_pk
                    #   DB client_uid (str)         -> client_id
                    #   DB client_id (int tenant FK) -> tenant_id
                    tenant_id = data.pop("client_id", None)
                    db_pk = data.pop("oauth_client_id", None)
                    db_uid = data.pop("client_uid", None)
                    data["tenant_id"] = tenant_id
                    data["client_pk"] = db_pk
                    data["client_id"] = db_uid or client_uid

- path: `../navigator-auth/navigator_auth/backends/oauth2/models.py`
  lines: 85-93
  symbol: `OAuthClient`
  excerpt: |
        # Public wire identifier (opaque, non-enumerable).
        client_id: str = Field()
        # Internal integer PK — None for in-memory / Redis clients.
        client_pk: Optional[int] = Field(default=None)
        # Owning tenant (auth.clients.client_id). Optional for memory and Redis.
        tenant_id: Optional[int] = Field(default=None)
        client_name: str = Field()
        client_secret: Optional[str] = Field(default=None)
        client_type: str = Field(default="public")

- path: `../navigator-auth/navigator_auth/backends/oauth2/models.py`
  lines: 99-107
  symbol: `OAuthClient`
  excerpt: |
        default_scopes: Union[str, list] = Field(default_factory=list)
        allowed_grant_types: list = Field(default_factory=list)
        # FEAT-095 TASK-040: how this client authenticates at the token endpoint —
        # "none" marks a public client (no secret; PKCE mandatory downstream).
        token_endpoint_auth_method: Optional[str] = Field(default=None)
        # "static" (operator-provisioned) | "dcr" (RFC 7591 self-registration).
        registration_source: str = Field(default="static")
        # FEAT-095 TASK-042: per-client access gate; DCR clients are born gated.
        enforce_access_gate: bool = Field(default=False)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1286-1289
  symbol: `Oauth2Provider._client_allows_grant`
  excerpt: |
            registered = [g for g in (getattr(client, "allowed_grant_types", None) or []) if g]
            if getattr(client, "registration_source", None) == "dcr":
                return grant_type != "client_credentials" and grant_type in registered
            return grant_type in (registered or DEFAULT_CLIENT_GRANT_TYPES)

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 3147-3156
  symbol: `Oauth2Provider._handle_client_credentials`
  excerpt: |
            # RFC 6749 §4.4: this grant MUST only be used by confidential clients.
            # A public client cannot authenticate, so it can never be the subject
            # of a token that represents the client itself.
            if self._is_public_client(client):
                return self._unauthorized_client("client_credentials")
            rejected = self._authenticate_client(client, payload, request)
            if rejected is not None:
                return rejected
            if not self._client_allows_grant(client, "client_credentials"):
                return self._unauthorized_client("client_credentials")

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

## Notes

- This is a ready 'one machine client per external customer' model: a statically provisioned confidential client with `client_credentials`, owned by a tenant (`tenant_id`), issuing Navigator JWTs that the main auth middleware already validates as Bearer (FN-020).
- Token audience for this grant is `'app'` (docstring, backend.py:3139).
- Whether Power BI can obtain such a token without a custom connector is an external question. [cross-lane: type=web_research, intent=can OData.Feed / Web.Contents in Power BI Service refresh with an OAuth2 client_credentials token from a non-Microsoft AS without a custom connector or gateway]
