---
id: F025
query_id: "Q043"
type: grep
intent: "Auth/navigator-auth settings consumed by QuerySource (backends, exclude lists, AZURE_*)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-025]
---

# F025 — conf.py holds no AZURE_/AUTH backend/API-key settings: only QS_PBAC_* flags; navigator-auth owns the auth configuration

## Summary

Grep of `querysource/conf.py` for `AUTH|AZURE|API_KEY|APIKEY|exclude` returns 13 lines, none about authentication backends: third-party keys (`REDASH_API_KEY`, `GOOGLE_*_API_KEY`, `GEOLOC_API_KEY`), Airtable OAuth scopes, and the PBAC flag `QS_PBAC_ALLOW_SESSIONLESS_AUTHZ` (default False). There is no `AZURE_*`, no `AUTHENTICATION_BACKENDS`, no exclude list and no API-key setting in QuerySource: those are read by navigator-auth from the same navconfig environment. PBAC-related names used elsewhere: `QS_PBAC_ENABLED`, `QS_POLICY_PATH`, `QS_PBAC_CACHE_TTL`, `QS_PBAC_STRICT_BOOT` (`querysource/services.py` L154-172).

## Citations

- path: `querysource/conf.py`
  lines: 490-495
  symbol: `QS_PBAC_ALLOW_SESSIONLESS_AUTHZ`
  excerpt: |
    490:# (request[AUTHZ_BACKEND_KEY]); it is then evaluated under a synthetic identity
    494:QS_PBAC_ALLOW_SESSIONLESS_AUTHZ = config.getboolean(
    495:    'QS_PBAC_ALLOW_SESSIONLESS_AUTHZ', fallback=False

- path: `querysource/conf.py`
  lines: 130-430
  symbol: `third-party API keys (unrelated)`
  excerpt: |
    130:REDASH_API_KEY = config.get('REDASH_API_KEY')
    330:GOOGLE_API_KEY = config.get('GOOGLE_API_KEY')
    331:GOOGLE_SEARCH_API_KEY = config.get('GOOGLE_SEARCH_API_KEY')
    333:GOOGLE_PLACES_API_KEY = config.get('GOOGLE_PLACES_API_KEY')
    430:GEOLOC_API_KEY = config.get('GEOLOC_API_KEY')

- path: `querysource/services.py`
  lines: 154-159
  symbol: `QuerySource.setup (QS_PBAC_ENABLED / QS_POLICY_PATH / QS_PBAC_CACHE_TTL)`
  excerpt: |
            if QS_PBAC_ENABLED:
                _pdp, _evaluator, _guardian = setup_pbac(
                    self.app,
                    policy_dir=QS_POLICY_PATH,
                    cache_ttl=QS_PBAC_CACHE_TTL,
                )

## Notes

- New OData settings (service root, page size, Entra audience / Application ID URI, authorization_uri tenant, allowed Power Query client ids) have no existing home: add them to `querysource/conf.py` via navconfig, per the codebase convention.
- [cross-lane: type=codebase-navauth, intent=AZURE_* / AUTHENTICATION_BACKENDS / exclude-list settings in navigator_auth/conf.py consumed when QS runs].

[citation-check: stale] querysource/conf.py:490-495 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/conf.py:130-430 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
