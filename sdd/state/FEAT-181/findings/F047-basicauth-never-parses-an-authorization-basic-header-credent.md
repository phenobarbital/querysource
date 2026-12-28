---
id: F047
query_id: "Q059"
type: read
intent: "Basic backend: Authorization: Basic parsing."
executed_at: 2026-12-27T23:37:30Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FN-008]
---

# F047 — BasicAuth never parses an `Authorization: Basic` header — credentials come from form/JSON bodies only

## Summary

Despite its name, `BasicAuth.get_payload` reads `[user, password]` only from a POST body (`multipart/*`, `x-www-form-urlencoded` or `application/json`), or from an encrypted `credentials` envelope when `AUTH_BASIC_SECURITY` is on; a GET with a plaintext password in the query is refused with 400. `check_credentials` reads the `Authorization` header exclusively as a Navigator JWT through `self._idp.get_payload`, which raises `AuthException('Invalid Authentication Scheme', 400)` for any scheme other than `AUTH_DEFAULT_SCHEME` (default `Bearer`). The only RFC 7617 Basic decoder in the package is the OAuth2 token-endpoint client authentication (`client_secret_basic`).

## Citations

- path: `../navigator-auth/navigator_auth/backends/basic.py`
  lines: 255-263
  symbol: `BasicAuth.get_payload`
  excerpt: |
            if request.method == "GET":
                if self.pwd_atrribute in request.query:
                    logging.getLogger(SECURITY_LOGGER).warning(
                        "BasicAuth: refused a GET login with a plaintext password in the query string"
                    )
                    raise InvalidAuth("Plaintext credentials are not accepted in the query string", status=400)
                if self._credentials_required and ENVELOPE_FIELD in request.query:
                    return await self._open_envelope(request.query[ENVELOPE_FIELD])
                return [None, None]

- path: `../navigator-auth/navigator_auth/backends/basic.py`
  lines: 269-276
  symbol: `BasicAuth.get_payload`
  excerpt: |
                data = await request.post()
                if len(data) <= 0:
                    return [None, None]
                if self._credentials_required:
                    return await self._encrypted_payload(data)
                user = data.get(self.username_attribute, None)
                password = data.get(self.pwd_atrribute, None)
                return [user, password]

- path: `../navigator-auth/navigator_auth/backends/basic.py`
  lines: 278-287
  symbol: `BasicAuth.get_payload`
  excerpt: |
                try:
                    data = await request.json()
                except Exception:  # pylint: disable=W0703
                    return [None, None]
                if self._credentials_required:
                    return await self._encrypted_payload(data)
                try:
                    return [data[self.username_attribute], data[self.pwd_atrribute]]
                except Exception:  # pylint: disable=W0703
                    return [None, None]

- path: `../navigator-auth/navigator_auth/backends/basic.py`
  lines: 579-583
  symbol: `BasicAuth.check_credentials`
  excerpt: |
            try:
                token = await self._idp.get_payload(request)
                _, payload = self._idp.decode_token(code=token)
                username = payload.get(self.username_attribute)
                user = await self._idp.get_user(username)

- path: `../navigator-auth/navigator_auth/backends/idp/__init__.py`
  lines: 342-351
  symbol: `IdentityProvider.get_payload`
  excerpt: |
        async def get_payload(self, request: web.Request):
            token = None
            if "Authorization" in request.headers:
                try:
                    scheme, token = request.headers.get(hdrs.AUTHORIZATION).strip().split(" ", 1)
                except ValueError as e:
                    raise AuthException("Invalid Authentication Header", status=400) from e
                if scheme != self.scheme:
                    raise AuthException("Invalid Authentication Scheme", status=400)
            return token

- path: `../navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: 1209-1217
  symbol: `Oauth2Provider client_secret_basic parsing`
  excerpt: |
            scheme, _, credentials = headers["Authorization"].partition(" ")
            if scheme.lower() != "basic":
                return self._invalid_client(request, "Unsupported client authentication method.")
            try:
                decoded = base64.b64decode(credentials.strip(), validate=True).decode("utf-8")
                client_id, secret = decoded.split(":", 1)
                client_id = unquote_plus(client_id, errors="strict")
            except ValueError:
                return self._invalid_client(request, "Invalid Basic credentials.")

- path: `../navigator-auth/navigator_auth/conf.py`
  lines: 441-441
  symbol: `AUTH_DEFAULT_SCHEME`
  excerpt: |
    AUTH_DEFAULT_SCHEME = config.get("AUTH_DEFAULT_SCHEME", fallback="Bearer")

## Notes

- Consequence for FEAT-181: a Power BI 'Basic' or 'Web API' credential carried in `Authorization: Basic ...` is rejected by every existing navigator-auth path (main middleware -> 401 `invalid_token`, FN-020; `APIKeyAuth.get_payload` -> ignored, FN-007). New code is required.
- Verification grep (`"Basic"|Basic realm|b64decode|scheme != ` over `navigator_auth/`, SAML excluded): Basic handling only at `backends/oauth2/backend.py:1209-1217` plus the `Basic realm="oauth2"` challenges (FN-009); scheme checks at `backends/abstract.py:175`, `backends/idp/__init__.py:349`, `backends/api.py:105`, `backends/token.py:83`, `backends/django.py:89` all compare against `self.scheme`.
