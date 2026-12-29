---
id: F034
query_id: "Q024-F1"
type: grep
intent: "Follow-up: per-driver capability declarations (capabilities / residual_scan class attributes on providers)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FC-034]
---

# F034 — Per-driver capability table = class attributes on providers (7 declarations)

## Summary

`BaseProvider` declares `capabilities = qsurl_caps.BASE` (select, filter, in_list, null_check) and `residual_scan = True`; subclasses override: `sqlProvider` = BASE + alias, sort, limit, offset; `pgProvider` and `bigqueryProvider` = sql + text_match; `mysqlProvider` and `sqlserverProvider` = BaseProvider + text_match (NO sort/limit/offset/alias pushdown); `cassandraProvider` = select, filter, in_list, null_check, limit with `residual_scan = False`. Every other provider inherits BASE. No provider declares `or`, `not`, `regex`, `distinct`, `functions` or `navigation`. The handler reads them from the built provider instance (`probe._qs.capabilities`, `probe._qs.residual_scan`).

## Citations

- path: `querysource/providers/abstract.py`
  lines: 42-45
  symbol: `BaseProvider.capabilities / residual_scan`
  excerpt: |
        #: qsurl capabilities this provider renders natively (querysource/qsurl/capabilities.py).
        capabilities: frozenset[str] = qsurl_caps.BASE
        #: False when a residual-only qsurl filter would be a full scan the store must not run.
        residual_scan: bool = True

- path: `querysource/providers/sql.py`
  lines: 44-44
  symbol: `sqlProvider.capabilities`
  excerpt: |
        capabilities = qsurl_caps.BASE | {qsurl_caps.ALIAS, qsurl_caps.SORT, qsurl_caps.LIMIT, qsurl_caps.OFFSET}

- path: `querysource/providers/pg.py`
  lines: 27-27
  symbol: `pgProvider.capabilities`
  excerpt: |
        capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH}

- path: `querysource/providers/cassandra.py`
  lines: 29-32
  symbol: `cassandraProvider.capabilities / residual_scan`
  excerpt: |
        capabilities = frozenset({
            qsurl_caps.SELECT, qsurl_caps.FILTER, qsurl_caps.IN_LIST, qsurl_caps.NULL_CHECK, qsurl_caps.LIMIT,
        })
        residual_scan = False

- path: `querysource/providers/mysql.py`
  lines: 40
  symbol: `mysqlProvider.capabilities`
  excerpt: |
    capabilities = BaseProvider.capabilities | {qsurl_caps.TEXT_MATCH}

- path: `querysource/providers/bigquery.py`
  lines: 28
  symbol: `bigqueryProvider.capabilities`
  excerpt: |
    capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH}

- path: `querysource/providers/sqlserver.py`
  lines: 31
  symbol: `sqlserverProvider.capabilities`
  excerpt: |
    capabilities = BaseProvider.capabilities | {qsurl_caps.TEXT_MATCH}

- path: `querysource/handlers/qsurl.py`
  lines: 266-270
  symbol: `QSUrlService.resolve_capabilities`
  excerpt: |
            probe = QS(slug=slug, conditions={}, request=request, tenant=tenant,
                       definition=request.get("qs_definition"), lazy=True)
            try:
                await probe.build_provider()
                return probe._qs.capabilities, probe._qs.residual_scan  # pylint: disable=protected-access

## Notes

- Power BI consequence: on MySQL / SQL Server slugs `$top`/`$skip`/`$orderby` are never pushed (always residual, capped by `QSURL_MAX_RESIDUAL_ROWS`); on PostgreSQL / BigQuery they are pushed only if the whole `$filter` was pushed.
- A `count` capability / implementation does not exist: `$count=true` and `/$count` require new work.
- The three `raw` excerpts (mysql, bigquery, sqlserver) come from a grep hit list, the others from ranged reads.
- Test: `tests/qsurl/test_provider_capabilities.py`.
