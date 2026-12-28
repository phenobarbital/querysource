---
id: F002
query_id: "Q020"
type: grep
intent: "Route registration for query services (where a new /odata/ route family is mounted)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-002]
---

# F002 — Routes are registered imperatively in QuerySource.setup(); execution handlers must also be listed in query_middleware

## Summary

All routes are added in `QuerySource.setup()` (`querysource/services.py`, L139-505) with `self.app.router.add_get/add_post/...` on one handler instance per family, each appended to a local `routes` list. Slug execution: `/api/v2/services/queries/{slug}` (GET/POST -> `QueryService.query`, PATCH -> `columns`, HEAD -> `get_columns`); qsurl: `/api/v1/services/qsurl/{path:.*}`; describe: `/api/v1/queries/describe`, `/api/v1/queries/{slug}/describe|columns` (+ `/api/v1/{tenant}/...`); tenant execution `/api/v1/{tenant}/queries/{slug}` and the API-key route `/api/v1/service/queries/{slug}` are registered LAST because aiohttp resolves in registration order. Execution handlers are additionally mapped to an operation label in `query_middleware({...})` (usage audit + API-key gate): a new OData handler must be added there or it is neither audited nor API-key-guarded.

## Citations

- path: `querysource/services.py`
  lines: 179-201
  symbol: `QuerySource.setup (slug routes)`
  excerpt: |
            r = self.app.router.add_get('/api/v2/services/queries/{slug}', qs.query, allow_head=False)
            routes.append(r)
            r = self.app.router.add_post('/api/v2/services/queries/{slug}', qs.query)
            routes.append(r)
            # get columns:
            r = self.app.router.add_patch('/api/v2/services/queries/{slug}', qs.columns)
            routes.append(r)
            # get columns but via HEAD:
            r = self.app.router.add_head('/api/v2/services/queries/{slug}', qs.get_columns)
    # (excerpt = lines 192-200)

- path: `querysource/services.py`
  lines: 203-206
  symbol: `QuerySource.setup (qsurl route)`
  excerpt: |
            ## qsurl (FEAT-152): HTSQL-style URL dialect, whole query in the path or <slug>?q=<rest>
            qsurl = QSUrlService()
            r = self.app.router.add_get('/api/v1/services/qsurl/{path:.*}', qsurl.query, allow_head=False)
            routes.append(r)

- path: `querysource/services.py`
  lines: 218-236
  symbol: `QuerySource.setup (describe routes)`
  excerpt: |
            dh = QueryDescribe()
            r = self.app.router.add_get('/api/v1/queries/describe', dh.describe_list, allow_head=True)
            routes.append(r)
            r = self.app.router.add_get('/api/v1/queries/{slug}/describe', dh.describe)
            routes.append(r)
            r = self.app.router.add_get('/api/v1/queries/vocabulary', dh.vocabulary)
            routes.append(r)
            r = self.app.router.add_get('/api/v1/queries/{slug}/columns', dh.columns)
            routes.append(r)
    # (excerpt = lines 219-227)

- path: `querysource/services.py`
  lines: 396-408
  symbol: `QuerySource.setup (tenant routes, ordering rule)`
  excerpt: |
            # Airtable OAuth) — aiohttp's UrlDispatcher resolves routes in
            # registration order, so /api/v1/{tenant}/... never shadows a
            # reserved literal first segment like "management"/"datasources"/
            # "qs" (AC-4 "legacy routes take precedence" /
            # "reserve management tenant routing... against raw routes").
            from .handlers import TenantQueryHandler
            th = TenantQueryHandler()
            # Reserve the literal service route before the generic tenant dispatcher.
            routes.append(self.app.router.add_get("/api/v1/service/queries/{slug}", th.service_query, allow_head=False))
            routes.append(self.app.router.add_post("/api/v1/service/queries/{slug}", th.service_query))
    # (excerpt = lines 399-408)

- path: `querysource/services.py`
  lines: 457-468
  symbol: `QuerySource.setup (query_middleware map)`
  excerpt: |
            self.app.middlewares.append(query_middleware({
                th.service_query: "service",
                th.query: "tenant",
                th.test_slug: "test",
                qs.query: "query",
                qs.test_slug: "test",
                qs.run_query: "raw",
                qsurl.query: "qsurl",
                executor.query: "executor",
                executor.dry_run: "dry_run",
    # (excerpt = lines 457-466)

- path: `querysource/services.py`
  lines: 150-159
  symbol: `QuerySource.setup (PBAC bootstrap)`
  excerpt: |
            # ── FEAT-091: PBAC bootstrap ──────────────────────────────────────
            # Runs after connection and template setup, before route registration.
            # setup_pbac() is idempotent: safe if setup() is called more than once.
            _svc_logger = logging.getLogger("querysource.services")
            if QS_PBAC_ENABLED:
                _pdp, _evaluator, _guardian = setup_pbac(
                    self.app,
                    policy_dir=QS_POLICY_PATH,
                    cache_ttl=QS_PBAC_CACHE_TTL,
                )

## Notes

- There is no route prefix/sub-application mechanism: an `/odata/...` family (service document, `$metadata`, `{EntitySet}`) is three more `add_get` lines here. A literal first segment such as `/odata` or `/api/v1/odata` must be registered BEFORE the generic `/api/v1/{tenant}/queries...` block only if it shares the `/api/v1/{tenant}` shape; `/api/v1/odata/...` would collide with `{tenant}=odata` unless registered earlier (as `management`, `datasources`, `qs`, `service` are).
- `$metadata` in an aiohttp route template: `$` is a literal in aiohttp path patterns (no escaping needed), not verified by test here.
- Brief names `/api/v2/services/queries/<slug>` as today's Power BI entry point — confirmed (L192).
