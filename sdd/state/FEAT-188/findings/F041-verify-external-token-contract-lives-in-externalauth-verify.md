---
id: F041
query_id: "Q053"
type: grep
intent: "verify_external_token contract and JWKS helper surface in ExternalAuth."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-002]
---

# F041 — verify_external_token contract lives in ExternalAuth; _verify_jwt is the shared JWKS verifier

## Summary

`verify_external_token(token, token_type, id_token) -> (userinfo, TokenResponse)` is declared on `ExternalAuth` (default raises `NotImplementedError`) and overridden only by `AzureAuth`, `GoogleAuth` and `GithubAuth`. The shared helper `ExternalAuth._verify_jwt(token, *, audience, issuer, jwks_url=None, tenant_id=None, leeway=30)` resolves the key through `jwksutils.get_public_key` in an executor, decodes with RS256/RS384/RS512, enforces `exp` + `aud`, and checks `iss` manually against a list. `PyJWKClient` is not used anywhere in `backends/`. The OAuth2 AS has its own JWKS publisher (`/oauth2/jwks`, `backends/idp/keys.py`).

## Citations

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1462-1467
  symbol: `ExternalAuth.verify_external_token`
  excerpt: |
        async def verify_external_token(
            self,
            token: str,
            token_type: str = "Bearer",
            id_token: Optional[str] = None,
        ) -> tuple[dict, TokenResponse]:

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1498-1498
  symbol: `ExternalAuth.verify_external_token`
  excerpt: |
            raise NotImplementedError(f"{self._service_name}: token exchange not supported")

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1500-1509
  symbol: `ExternalAuth._verify_jwt`
  excerpt: |
        async def _verify_jwt(
            self,
            token: str,
            *,
            audience: Any,
            issuer: Any,
            jwks_url: Optional[str] = None,
            tenant_id: Optional[str] = None,
            leeway: int = 30,
        ) -> dict:

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1527-1534
  symbol: `ExternalAuth._verify_jwt`
  excerpt: |
                public_key = await loop.run_in_executor(
                    self.executor,
                    jwksutils.get_public_key,
                    token,
                    tenant_id,
                    None,
                    jwks_url,
                )

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1540-1549
  symbol: `ExternalAuth._verify_jwt`
  excerpt: |
                claims = jwt.decode(
                    token,
                    key=public_key,
                    algorithms=["RS256", "RS384", "RS512"],
                    audience=audience,
                    # `iss` is verified manually right below: PyJWT's built-in
                    # `issuer=` check only accepts a single value, but Azure
                    # tokens may be valid under either of two issuer forms.
                    options={"verify_iss": False},
                    leeway=leeway,

- path: `../navigator-auth/navigator_auth/backends/external.py`
  lines: 1559-1565
  symbol: `ExternalAuth._verify_jwt`
  excerpt: |
            token_iss = claims.get("iss")
            if token_iss not in issuers:
                self.logger.warning(
                    f"{self._service_name}: JWT wrong issuer iss={token_iss!r} " f"expected={list(issuers)!r}"
                )
                raise InvalidAuth("wrong_issuer")
            return claims

- path: `../navigator-auth/navigator_auth/backends/google.py`
  lines: 228-228
  symbol: `GoogleAuth.verify_external_token`
  excerpt: |
    async def verify_external_token(

- path: `../navigator-auth/navigator_auth/backends/github.py`
  lines: 249-249
  symbol: `GithubAuth.verify_external_token`
  excerpt: |
    async def verify_external_token(

- path: `../navigator-auth/navigator_auth/backends/azure.py`
  lines: 595-595
  symbol: `AzureAuth.verify_external_token`
  excerpt: |
    async def verify_external_token(

- path: `../navigator-auth/navigator_auth/backends/adfs.py`
  lines: 36-36
  symbol: `adfs imports get_public_key`
  excerpt: |
    from .jwksutils import get_public_key

- path: `../navigator-auth/navigator_auth/backends/idp/keys.py`
  lines: 199-199
  symbol: `JWK Set builder (idp keys)`
  excerpt: |
    """The public JWK Set (RFC 7517) for ``GET /oauth2/jwks``."""

## Notes

- Failure reasons are `InvalidAuth` with codes `bad_signature`, `wrong_audience`, `wrong_issuer`, `expired`.
- `_verify_jwt` is an instance method of `ExternalAuth` (needs `self.executor`, `self.logger`, `self._service_name`); an Entra bearer strategy would either hold the loaded `AzureAuth` instance (`app['auth'].backends`) or reimplement the ~40 lines.
- `adfs.py` imports `get_public_key` for its own login flow but does not override `verify_external_token`.
