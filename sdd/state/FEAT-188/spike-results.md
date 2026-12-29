# FEAT-188 spike results

Endpoint: scripts/odata_spike/server.py — Power BI Desktop version: — Date:

| Spike | Client | Gateway | Result (pass / fail / not offered) | Evidence (redacted) |
|---|---|---|---|---|
| 1 Basic key | Desktop | n/a | | |
| 1 Basic key | Service on-demand | with gateway | | |
| 1 Basic key | Service scheduled | with gateway | | |
| 1 Basic key | Service scheduled | without gateway | | |
| 2 Organizational account | Desktop | n/a | | |
| 2 Organizational account | Service scheduled | per result of row above | | |
| 3 Folding on created_at_date | Desktop incremental policy | n/a | | exact $filter text: |
| 3 Folding on created_at | Desktop incremental policy | n/a | | exact $filter text: |

authorization_uri used:
Decision for Module 2 (keep the _date rewrite / filter the physical timestamp):
Decision for Module 7 (transports to support):
