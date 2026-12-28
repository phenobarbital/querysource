---
id: F033
query_id: "Q050"
type: glob
intent: "Existing tests for qsurl + auth to mirror for OData."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-033]
---

# F033 — Existing test suites to mirror: tests/qsurl (14 test modules + corpus.json), tests/auth (14), tests/handlers (24), tests/e2e dry-run harness

## Summary

Glob results. `tests/qsurl/`: conftest.py, corpus.json (Rust/Lark parity corpus), test_core, test_translate, test_residual, test_qs_residual, test_provider_capabilities, test_error_envelope, test_fallback, test_parity, test_gbnf, test_docs, test_perf, test_pg_ilike, test_case_insensitive_tokens, test_wheel_layout. `tests/auth/`: test_service_apikey, test_slug_visibility, test_principal, test_enforcement, test_user_filter(+_options,+_value_types), test_credentials, test_group_gate, test_identity_tokens, test_pbac_bootstrap/runtime/strict_boot, test_resource_types_semantic. `tests/handlers/`: test_qsurl_service, test_describe_{columns,detail,list,tenant,vocabulary,fallback_flag,user_filtering}, test_abstract_pbac_helpers, test_queryservice_pbac_smoke, test_pagination_describe_helpers, plus management/multiquery suites. Also `tests/e2e/test_qsurl_dry_run.py` (split -> QS with real dialect parsers), `tests/test_route_registration.py`, `tests/test_query_log.py`, `tests/test_request_gate.py`, `tests/live/` (needs PG/Redis, `-m live`).

## Citations

- path: `tests/qsurl`
  lines: n/a
  symbol: `(glob)`
  excerpt: |
    conftest.py corpus.json test_case_insensitive_tokens.py test_core.py test_docs.py test_error_envelope.py test_fallback.py test_gbnf.py test_parity.py test_perf.py test_pg_ilike.py test_provider_capabilities.py test_qs_residual.py test_residual.py test_translate.py test_wheel_layout.py

- path: `tests/auth`
  lines: n/a
  symbol: `(glob)`
  excerpt: |
    test_credentials.py test_enforcement.py test_group_gate.py test_identity_tokens.py test_pbac_bootstrap.py test_pbac_runtime.py test_pbac_strict_boot.py test_principal.py test_resource_types_semantic.py test_service_apikey.py test_slug_visibility.py test_user_filter_options.py test_user_filter.py test_user_filter_value_types.py

- path: `tests/handlers`
  lines: n/a
  symbol: `(glob)`
  excerpt: |
    conftest.py test_abstract_pbac_helpers.py test_airtable_oauth.py test_describe_columns.py test_describe_detail.py test_describe_fallback_flag.py test_describe_list.py test_describe_tenant.py test_describe_user_filtering.py test_describe_vocabulary.py test_management_moves_stores_pbac.py test_management_pbac.py test_manager_run_as.py test_multiquery_pbac_smoke.py test_pagination_describe_helpers.py test_qsurl_service.py test_queryexecutor_pbac_smoke.py test_queryexecutor_readonly.py test_querymanager_pagination.py test_query_param_exclusion.py test_queryservice_definition_forwarding.py test_queryservice_driver_rawquery_pbac.py test_queryservice_pbac_smoke.py test_semantic_catalog.py test_variables_sql.py

- path: `tests/handlers/test_qsurl_service.py`
  lines: n/a (wiki page content)
  symbol: `_handler / test_pbac_deny_before_capability_probe`
  excerpt: |
    def _handler() -> QSUrlService:
        h = QSUrlService.__new__(QSUrlService)
        h.logger = MagicMock()
        h._loop = None
        h.debug = False

- path: `tests/auth/test_service_apikey.py`
  lines: n/a (wiki page content)
  symbol: `service fixture`
  excerpt: |
        app = web.Application()
        QuerySource(lazy=True).setup(app)
        app.on_startup.clear()
        app.on_shutdown.clear()
        app["qs_tenant_registry"] = TenantRegistry()

- path: `tests/qsurl/test_translate.py`
  lines: 52-187 (wiki symbol index)
  symbol: `test_* functions`
  excerpt: |
    test_leaf_table_on_pg L52-54
    test_root_or_is_full_residual L79-83
    test_duplicate_key_goes_residual L86-91
    test_window_rules L107-128
    test_cost_residual_only_without_scan L171-175

## Notes

- Patterns worth copying: (1) handler unit tests build the handler with `__new__` and mock `query_parameters`/`match_parameters`/`json_data`, patching the front-end `parse` to isolate handler logic (test_qsurl_service); (2) API-key/auth boundary tests mount the PRODUCTION routes via `QuerySource(lazy=True).setup(app)` with the real navigator-auth `APIKeyAuth.auth_middleware` and a temp PBAC policy YAML (test_service_apikey) — the right template for Entra Bearer + API-key tests on the OData routes; (3) a shared corpus file for parser parity (tests/qsurl/corpus.json) — template for an OData `$filter` corpus; (4) `tests/test_route_registration.py` asserts routes are registered.
- pytest config: `asyncio_mode = auto` (project conventions); markers include `perf` and `live`.
- These descriptions come from the wiki pages/symbol index of the test files (no raw reads spent on tests).

[citation-check: stale] tests/qsurl/test_translate.py:52-187 (wiki symbol index) — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
