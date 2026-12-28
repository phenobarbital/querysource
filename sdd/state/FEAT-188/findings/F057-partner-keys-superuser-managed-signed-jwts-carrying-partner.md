---
id: F057
query_id: "Q069"
type: read
intent: "Partners handler (external partner/client identities)."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-018]
---

# F057 — Partner keys: superuser-managed signed JWTs carrying partner + programs, presented as `Bearer <tenant>:<jwt>`

## Summary

`PartnerKey` (`auth.partner_keys`) has `name`, `partner`, `issuer`, `token` (a plaintext JWT signed with `AUTH_TOKEN_SECRET`, returned once on creation), `revoked`, `enabled`, `grants` (dict) and `programs` (list). `PartnerKeyHandler` is superuser-only and policy-gated. The token is consumed by `TokenAuth` ('Partner Token authentication'): the client sends `Authorization: Bearer <tenant>:<jwt>`, the backend splits on `:`, verifies the JWT, checks the row is enabled, not revoked and that `<tenant>` is in `programs`, then issues a Navigator session token. It is the existing model for external partner identities scoped to programs/tenants.

## Citations

- path: `../navigator-auth/navigator_auth/handlers/partners.py`
  lines: 17-26
  symbol: `PartnerKey`
  excerpt: |
    class PartnerKey(SafeModel):
        partner_id: UUID = Column(required=True, primary_key=True, db_default="auto", repr=False)
        name: str = Column(required=True)
        partner: str = Column(required=True)
        issuer: str = Column(required=True, default="navigator")
        token: str = Column(required=True)
        created_at: datetime = Column(required=False, default=datetime.now)
        revoked: bool = Column(default=False)
        enabled: bool = Column(default=True)
        grants: dict = Column(default_factory=dict)

- path: `../navigator-auth/navigator_auth/handlers/partners.py`
  lines: 36-42
  symbol: `PartnerKeyHandler`
  excerpt: |
    @first_party_only()
    class PartnerKeyHandler(OwnerOrSuperuserGuard, ModelHandler):
        """Superuser-only CRUD over ``auth.partner_keys`` (FEAT-105, G8).

        Partner keys have no owner, so every verb is superuser-only and
        policy-gated. ``token`` holds a plaintext signed JWT and is returned
        **once**, in the creation response, and never on a read or an update.

- path: `../navigator-auth/navigator_auth/handlers/partners.py`
  lines: 70-76
  symbol: `PartnerKeyHandler._get_token`
  excerpt: |
            try:
                payload = {"name": data["name"], "partner": data["partner"], "issuer": AUTH_TOKEN_ISSUER}
            except KeyError as exc:
                raise ConfigError(f"Invalid Data for Partner Token Creation: {exc}") from exc
            key = _independent_secret("AUTH_TOKEN_SECRET")
            try:
                return jwt.encode(payload=payload, key=key, algorithm=AUTH_JWT_ALGORITHM)

- path: `../navigator-auth/navigator_auth/backends/token.py`
  lines: 79-88
  symbol: `TokenAuth.get_payload`
  excerpt: |
                    try:
                        scheme, token = request.headers.get("Authorization").strip().split(" ", 1)
                    except ValueError as ex:
                        raise AuthException("Invalid authorization Header", status=400) from ex
                    if scheme != self.scheme:
                        raise AuthException("Invalid Authorization Scheme", status=400)
                    try:
                        tenant, token = token.split(":")
                    except ValueError:
                        pass

- path: `../navigator-auth/navigator_auth/backends/token.py`
  lines: 111-113
  symbol: `TokenAuth.authenticate`
  excerpt: |
                payload = jwt.decode(token, AUTH_TOKEN_SECRET, algorithms=[AUTH_JWT_ALGORITHM], leeway=30)
                self.logger.debug(f"Decoded Token: {payload!s}")
                data = await self.check_token_info(request, tenant, payload)

- path: `../navigator-auth/navigator_auth/backends/token.py`
  lines: 168-172
  symbol: `TokenAuth.check_token_info`
  excerpt: |
            sql = """
            SELECT name, partner, grants, programs FROM auth.partner_keys
            WHERE name=$1 AND partner=$2
            AND enabled = TRUE AND revoked = FALSE AND $3= ANY(programs)
            """

- path: `../navigator-auth/navigator_auth/backends/token.py`
  lines: 137-146
  symbol: `TokenAuth.authenticate`
  excerpt: |
                    user = {
                        "name": data["name"],
                        "partner": username,
                        "issuer": AUTH_TOKEN_ISSUER,
                        "programs": programs,
                        "grants": grants,
                        "tenant": tenant,
                        "id": data["name"],
                        "user_id": uid,
                        self.session_id_property: session.session_id,

- path: `../navigator-auth/navigator_auth/backends/api.py`
  lines: 107-109
  symbol: `APIKeyAuth.get_payload (partner token detection)`
  excerpt: |
                    if ":" in token:
                        # is an Partner Token, not API
                        return [None, None]

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 119-119
  symbol: `AUTH_MECHANISM_PARTNER`
  excerpt: |
    AUTH_MECHANISM_PARTNER = "partner"

## Notes

- `TokenAuth.authenticate` is a login step returning `{token: '<tenant>:<navigator jwt>', refresh_token, ...}` (token.py:154); the partner JWT payload built by `_get_token` is name/partner/issuer only (no `exp`).
- Partner tokens use the Bearer scheme with a `tenant:` prefix; Power BI cannot produce that shape natively, so partners are a tenancy model to reuse (partner -> programs), not a transport.
[cross-lane: type=read, intent=how QuerySource maps navigator-auth programs/partner/tenant onto allowed slugs (querysource/tenants.py, querysource/auth/slug_visibility.py)]
