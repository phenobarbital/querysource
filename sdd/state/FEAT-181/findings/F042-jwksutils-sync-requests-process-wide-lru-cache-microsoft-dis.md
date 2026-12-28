---
id: F042
query_id: "Q054"
type: read
intent: "JWKS utilities."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-003]
---

# F042 — jwksutils: sync requests + process-wide lru_cache, Microsoft discovery by tenant

## Summary

`jwksutils` resolves a signing key by `kid` (fallback `x5t`) from a JWKS fetched either from an explicit `jwks_url` or from the OIDC discovery document `https://login.microsoftonline.com/{tenant|common}/.well-known/openid-configuration` (v1 discovery URL, no `/v2.0`). It uses blocking `requests.get(timeout=60)` and caches the JWKS with a bare `functools.lru_cache` — no TTL and no refetch on an unknown `kid` (raises `InvalidToken('Unknown kid')`). Only RSA keys are converted (`rsa_pem_from_jwk`).

## Citations

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  lines: 60-65
  symbol: `_fetch_discovery_meta`
  excerpt: |
    def _fetch_discovery_meta(tenant_id=None, discovery_url: str = None):
        if not discovery_url:
            if not tenant_id:
                discovery_url = "https://login.microsoftonline.com/common/.well-known/openid-configuration"
            else:
                discovery_url = f"https://login.microsoftonline.com/{tenant_id}/.well-known/openid-configuration"

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  lines: 76-83
  symbol: `get_kid`
  excerpt: |
    def get_kid(token):
        headers = jwt.get_unverified_header(token)
        if not headers:
            raise InvalidToken("missing headers")
        try:
            return headers["kid"]
        except KeyError:
            return headers["x5t"]

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  lines: 94-95
  symbol: `get_jwks`
  excerpt: |
    @functools.lru_cache
    def get_jwks(tenant_id: str = None, discovery_url: str = None, jwks_url: str = None):

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  lines: 104-111
  symbol: `get_jwks`
  excerpt: |
        uri = jwks_url or get_jwks_uri(tenant_id, discovery_url)
        try:
            response = requests.get(uri, timeout=60)
            response.raise_for_status()
        except requests.exceptions.HTTPError as err:
            logging.debug(response.text)
            raise InvalidToken(f"Error getting issuer jwks from {uri}", err) from err
        return response.json()

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  lines: 114-118
  symbol: `get_jwk`
  excerpt: |
    def get_jwk(kid, tenant_id: str = None, discovery_url: str = None, jwks_url: str = None):
        for jwk in get_jwks(tenant_id, discovery_url, jwks_url).get("keys"):
            if jwk.get("kid") == kid:
                return jwk
        raise InvalidToken("Unknown kid")

- path: `../navigator-auth/navigator_auth/backends/jwksutils.py`
  lines: 121-124
  symbol: `get_public_key`
  excerpt: |
    def get_public_key(token, tenant_id: str = None, discovery_url: str = None, jwks_url: str = None):
        kid = get_kid(token)
        jwk = get_jwk(kid, tenant_id, discovery_url, jwks_url)
        return rsa_pem_from_jwk(jwk)

## Notes

- Risk for a long-lived resource server: Microsoft rotates signing keys; with the un-expiring `lru_cache` a rotated `kid` fails until process restart. A FEAT-181 validator should add TTL / refetch-on-miss (in navigator-auth or locally).
- Blocking I/O is tolerable only because `_verify_jwt` runs it in an executor (FN-002).
- It uses `requests`, which QuerySource conventions forbid in NEW QuerySource code: calling the navigator-auth helper is fine, copying it into QuerySource is not.
