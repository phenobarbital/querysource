---
id: F027
query_id: "Q045"
type: grep
intent: "Row limits, max rows, timeouts and pagination guards."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-027]
---

# F027 — Limits inventory: no global row cap on slug execution; QSURL_MAX_RESIDUAL_ROWS=50000 is the only data-size guard on the URL front-end

## Summary

Guards found: `QSURL_MAX_RESIDUAL_ROWS` (default 50000, residual stage only), provider `residual_scan=False` (Cassandra), `DEFAULT_QUERY_TIMEOUT` (3600; cache backends / interfaces), `QS._timeout = 360000` hard-coded in `QS.__init__`, `QWORKER_QUERY_TIMEOUT` (60), `QS_DESCRIBE_MAX_SCAN` (10000 slugs for describe lists), semantic-layer caps `QS_SEMANTIC_MAX_LIMIT` (5000) / `QS_SEMANTIC_MAX_FILTERS` (32), multi-query caps (`MULTIQS_*`), and handler pagination `DEFAULT_PAGE_SIZE=50` / `MAX_PAGE_SIZE=200` which applies to slug LISTINGS (management/describe), not to query results. For slug execution, `querylimit` / `_limit` / `_offset` are optional caller-supplied conditions (`QueryObject`): there is no server-enforced maximum row count, no default page size and no `nextLink`-style continuation for result sets.

## Citations

- path: `querysource/conf.py`
  lines: 117,390,410,417,501-502,551
  symbol: `limits / timeouts`
  excerpt: |
    querysource/conf.py:117:DEFAULT_QUERY_TIMEOUT = config.getint('DEFAULT_QUERY_TIMEOUT', fallback=3600)
    querysource/conf.py:390:QS_DESCRIBE_MAX_SCAN = config.getint('QS_DESCRIBE_MAX_SCAN', fallback=10000)
    querysource/conf.py:410:DEFAULT_QUERY_TIMEOUT = config.getint('DEFAULT_QUERY_TIMEOUT', fallback=3600)
    querysource/conf.py:417:QSURL_MAX_RESIDUAL_ROWS = config.getint("QSURL_MAX_RESIDUAL_ROWS", fallback=50000)
    querysource/conf.py:501:QS_SEMANTIC_MAX_LIMIT = config.getint('QS_SEMANTIC_MAX_LIMIT', fallback=5000)
    querysource/conf.py:502:QS_SEMANTIC_MAX_FILTERS = config.getint('QS_SEMANTIC_MAX_FILTERS', fallback=32)
    querysource/conf.py:551:QWORKER_QUERY_TIMEOUT = config.getint('QWORKER_QUERY_TIMEOUT', fallback=60)

- path: `querysource/handlers/_pagination.py`
  lines: 39-40
  symbol: `DEFAULT_PAGE_SIZE / MAX_PAGE_SIZE`
  excerpt: |
    DEFAULT_PAGE_SIZE: int = 50
    MAX_PAGE_SIZE: int = 200

- path: `querysource/models.py`
  lines: 41-44
  symbol: `QueryObject.querylimit / _limit / _offset`
  excerpt: |
        # Limiting Query:
        querylimit: Optional[int]
        _limit: Optional[int]
        _offset: Optional[int]

- path: `querysource/queries/qs.py`
  lines: 83-83
  symbol: `QS.__init__ (_timeout)`
  excerpt: |
            self._timeout = 360000

- path: `querysource/queries/qs.py`
  lines: 144-150
  symbol: `QS._apply_residual (cost guard)`
  excerpt: |
            n = len(result)
            if n > conf.QSURL_MAX_RESIDUAL_ROWS:
                raise QSUrlError(
                    "cost",
                    f"residual stage over {n} rows exceeds "
                    f"QSURL_MAX_RESIDUAL_ROWS={conf.QSURL_MAX_RESIDUAL_ROWS}; push down a narrower filter",
                )

- path: `querysource/qsurl/translate.py`
  lines: 296-301
  symbol: `split (residual_scan cost guard)`
  excerpt: |
        if not residual_scan and plan.filter is not None and not conditions.get("filter"):
            raise QSUrlError(
                "cost",
                "residual-only filter on a provider that forbids scans (residual_scan=False); "
                "push down at least one condition",
            )

## Notes

- `DEFAULT_QUERY_TIMEOUT` is defined twice in conf.py (L117 and L410, same default).
- OData needs to ADD: a server-driven page size (`$top` default/max) with `@odata.nextLink`, and a policy for non-pushable `$filter` on big sets (reuse the `cost` error kind). With `$skip`-based paging over a non-pushable window, every page re-fetches the full pushdown result (window is residual, FC-005) — note for the design.
- Brief task 8 ("reject full scans caused by filters that cannot be pushed down") is already implemented for qsurl by the two guards cited; OData inherits them only if it goes through `translate.split` + `QS(residual=...)`.

[citation-check: stale] querysource/conf.py:117,390,410,417,501-502,551 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
