# FEAT-188 spike results

Endpoint: scripts/odata_spike/server.py — Power BI Desktop version: not recorded — Date: 2026-12-29

| Spike | Client | Gateway | Result (pass / fail / not offered) | Evidence (redacted) |
|---|---|---|---|---|
| 1 Basic key | Desktop | n/a | pass | 12 rows loaded (two pages of 6) over public HTTPS (ngrok) |
| 1 Basic key | Service on-demand | without gateway (none available; with-gateway not run) | pass | refresh now completed |
| 1 Basic key | Service scheduled | with gateway | | |
| 1 Basic key | Service scheduled | without gateway | | |
| 2 Organizational account | Desktop | n/a | not run — deferred by owner, follow-up issue:677178966723 | needs a verified domain and Entra app registration |
| 2 Organizational account | Service scheduled | per result of row above | not run — deferred by owner, follow-up issue:677178966723 | |
| 3 Folding on created_at_date | Desktop incremental policy | n/a | pass (manual query filter, window 2026-01-01..03: 6 rows; incremental policy not yet applied) | exact $filter text: `created_at_date ge 2026-01-01 and created_at_date lt 2026-01-03` ($top=100) |
| 3 Folding on created_at | Desktop incremental policy | n/a | pass (manual query filter, window 2026-01-01..03: 6 rows; incremental policy not yet applied) | exact $filter text: `created_at ge 2026-01-01T00:00:00Z and created_at lt 2026-01-03T00:00:00Z` ($top=100) |

authorization_uri used:
Decision for Module 2 (keep the _date rewrite / filter the physical timestamp): keep the _date rewrite (both columns folded).
Decision for Module 7 (transports to support): Basic (API key) verified; Entra bearer kept as designed but unverified (issue:677178966723).
- Basic worked with the Bearer-only challenge (ODATA_SPIKE_BASIC_CHALLENGE unset); no Basic challenge needed so far.
- Service on-demand refresh with Basic succeeded; no gateway was used.
