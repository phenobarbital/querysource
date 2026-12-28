---
id: F038
query_id: "Q032-F1"
type: read
intent: "Follow-up: provider.describe_columns() implementations — where typed per-slug columns can come from without executing the query."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FC-038]
---

# F038 — describe_columns(): BaseProvider returns untyped names; pgProvider returns typed columns from a prepared statement

## Summary

`BaseProvider.describe_columns()` returns `[{'name', 'type': None}]` derived from `self.columns()` and `[]` when unsupported; it never executes. `pgProvider.describe_columns()` prepares the rendered query (`conn.prepare(self._query)`) and returns `{'name': a.name, 'type': a.type.name}` per attribute — i.e. PostgreSQL type names (`int4`, `text`, `timestamptz`, `numeric`, `jsonb`...), which is the natural input for an Edm type map. Per the wiki symbol index the only other override is `semanticProvider.describe_columns` (`querysource/providers/semantic.py` L182-198, types from the compiler catalog).

## Citations

- path: `querysource/providers/abstract.py`
  lines: 307-330
  symbol: `BaseProvider.describe_columns`
  excerpt: |
            try:
                cols = await self.columns()
            except (AttributeError, NotImplementedError):
                return []
            if not cols:
                return []
            result = []
            for item in cols:
                if isinstance(item, str):
                    result.append({"name": item, "type": None})
    # (excerpt = lines 313-322)

- path: `querysource/providers/pg.py`
  lines: 64-89
  symbol: `pgProvider.describe_columns`
  excerpt: |
            try:
                async with await self._connection.connection() as conn:
                    stmt, _ = await conn.prepare(self._query)
                    return [
                        {
                            "name": a.name,
                            "type": getattr(getattr(a, "type", None), "name", None)
                        }
                        for a in stmt.get_attributes()
                    ]
    # (excerpt = lines 76-85)

## Notes

- For non-pg providers (BigQuery, MySQL, SQL Server, Cassandra, REST...) types are unavailable through this API today -> $metadata needs either per-provider implementations, a declared schema, or dtype inference from a sample (pandas dtypes).
- Tests to mirror: `tests/unit/test_provider_describe_columns.py`, `tests/handlers/test_describe_columns.py` (wiki symbol index).
- [cross-lane: type=external, intent=PostgreSQL type name -> Edm.* mapping table incl. timestamptz->Edm.DateTimeOffset, numeric->Edm.Decimal, jsonb/arrays].
