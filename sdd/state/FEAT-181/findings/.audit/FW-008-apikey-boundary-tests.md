---
id: FW-008
query_id: Q008
type: wiki_page
lane: wiki
intent: "API-key boundary tests with real navigator-auth middleware + PBAC (commit 62850062)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: 4488   # wall time of the parallel wiki batch, not per query
parent_id: null
depth: 0
---

# FW-008 — API keys are already accepted on exactly one route, with hard constraints the OData route must inherit or renegotiate

## Summary

tests/auth/test_service_apikey.py pins the contract shipped in commit 62850062: with navigator-auth 1.0's `APIKeyAuth` middleware, only `GET`/`POST /api/v1/service/queries/{slug}` carry the `__allow_apikeys__` marker; a key sent to any other route (`/api/v1/queries/run`, `/api/v3/queries[...]`, `/api/v1/{tenant}/queries/{slug}`, `/api/v2/services/queries/{slug}`, `/api/v2/test/queries`, and `?apikey=` on the service route) is 403 before `authorize` runs. The handler is `TenantQueryHandler.service_query` (querysource/handlers/tenant.py L277-305): it requires `request[AUTH_MECHANISM_KEY] == AUTH_MECHANISM_APIKEY`, `authenticated is True`, an `X-API-KEY` header and `claims.user_id` (else 401); requires `app["security"]` and `app["policy_evaluator"]` (else 403 — a key never works without PBAC); then builds a request-local `request["user_session"]` from the key's claims and never loads a cookie session. Further pinned rules: a stored multi (`provider == "multi"`) is 403 for keys; PBAC `slug:execute`/`driver:use` denial is 404 before the repository is touched; invalid key or empty claims is 401 and is never "repaired" by a cookie; usage is audited (`querysource.slug=report`, SUCCESS/ERROR). The key's owner identity (`user_id`, `username`, `groups`, `roles`) drives PBAC and the provider credential profile.

## Citations

- path: `tests/auth/test_service_apikey.py`
  symbol: `test_key_restrictions`
  wiki_page_id: `querysource::file:tests/auth/test_service_apikey.py`
  score: 1
  excerpt: |
    assert {(r.method, r.resource.canonical) for r in routes if getattr(r.handler, "__allow_apikeys__", False)} == {
        (method, "/api/v1/service/queries/{slug}") for method in ("GET", "POST")
    }
    for path in (
        "/api/v1/queries/run", "/api/v3/queries", "/api/v3/queries/report", "/api/v1/acme/queries/report",
        "/api/v1/queries/acme/report", "/api/v2/services/queries/report", "/api/v2/test/queries", _PATH + "?apikey=x",
    ):
        response = await service.client.post(path, headers=service.headers)
        assert response.status == 403, path

- path: `tests/auth/test_service_apikey.py`
  symbol: `test_key_uses_owner_and_no_session`
  wiki_page_id: `querysource::file:tests/auth/test_service_apikey.py`
  excerpt: |
    service.cookie.assert_not_awaited()
    ...
    assert request["user_session"][conf.AUTH_SESSION_OBJECT] == service.claims
    assert service.source.await_args.kwargs["tenant"] is None
    record, status, actor = service.audit.await_args.args
    assert status == "SUCCESS" and actor.id == "7"
    assert "querysource.slug=report" in record.response

- path: `tests/auth/test_service_apikey.py`
  symbol: `test_key_cannot_dispatch_stored_multi`
  wiki_page_id: `querysource::sym:tests/auth/test_service_apikey.py#test_key_cannot_dispatch_stored_multi`
  excerpt: |
    service.definition.runtime.provider = "multi"
    assert (await service.client.get(_PATH, headers=service.headers)).status == 403

- path: `tests/auth/test_service_apikey.py`
  symbol: `test_key_requires_pbac`
  wiki_page_id: `querysource::file:tests/auth/test_service_apikey.py`
  excerpt: |
    """A missing policy evaluator cannot authorize a key even in a permissive host."""
    service.client.server.app.pop("policy_evaluator")
    assert (await service.client.get(_PATH, headers=service.headers)).status == 403

- path: `tests/auth/test_service_apikey.py`
  symbol: `test_invalid_key_or_missing_identity`
  wiki_page_id: `querysource::file:tests/auth/test_service_apikey.py`
  excerpt: |
    """Never use a cookie to repair an invalid or unverified API-key request."""

- path: `querysource/handlers/tenant.py`
  lines: 277-305
  symbol: `TenantQueryHandler.service_query`
  wiki_page_id: `querysource::sym:querysource/handlers/tenant.py#TenantQueryHandler.service_query`
  score: 0.35
  excerpt: |
    keyed = request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY
    if keyed or "X-API-KEY" in request.headers:
        ...
        if request.app.get("security") is None or request.app.get("policy_evaluator") is None:
            raise web.HTTPForbidden()
        request["user_session"] = {
            "user_id": claims["user_id"], "username": claims.get("username"),
            "userinfo": claims,  # PostgreSQL credential profile
            AUTH_SESSION_OBJECT: claims,
        }

- path: `querysource/queries/query_log.py`
  symbol: `query_middleware`
  wiki_page_id: `querysource::sym:querysource/queries/query_log.py#query_middleware`
  score: 0.2
  excerpt: |
    Observe only registered execution handlers, including their auth failures.

## Notes

- Decision memory `querysource::mem-2e178680d6f6`: "QuerySource con navigator-auth 1.0 activa PBAC y arranque estricto por defecto. Solo GET/POST /api/v1/service/queries/{slug} usa allow_apikeys para consultas simples del almacén predeterminado. ... Query Executor y MultiQuery, incluidos pipelines guardados, excluyen API keys."
- Direct conflicts with the brief: (1) the brief's §4.2 expects the key as the password of a Basic `Authorization` header; navigator-auth reads keys ONLY from `X-API-KEY` or `?apikey=` (FW-016), and QuerySource additionally rejects `?apikey=` on its opted-in route; (2) keys currently work only on the default store (`tenant is None`), not on tenant stores; (3) the brief's "today they use /api/v2/services/queries/<slug>" is a route where keys are now refused with 403.
- A new OData route must carry `__allow_apikeys__` to accept keys at all and would change the exact-set assertion in `test_key_restrictions`.
- `query_middleware` (querysource/queries/query_log.py) emits usage telemetry only for registered execution handlers; a new OData handler needs to be registered there to be audited.
- [cross-lane: type=read, intent=querysource/handlers/tenant.py L260-310 and querysource/services.py: how the service route is registered and marked with allow_apikeys]
- [cross-lane: type=web, intent=does Power BI OData.Feed "Web API" credential send the key in a custom header (ApiKeyName) or as Basic password — decides whether a Basic→X-API-KEY adapter is needed]
