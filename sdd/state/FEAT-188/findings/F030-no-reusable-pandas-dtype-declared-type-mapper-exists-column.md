---
id: F030
query_id: "Q047"
type: grep
intent: "dtype / column-type inference helpers (pandas → declared types)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-030]
---

# F030 — No reusable pandas-dtype -> declared-type mapper exists; column types today come from provider prepare or ad-hoc dtype checks

## Summary

Grep for `dtypes|infer_objects|convert_dtypes|column_types|get_columns` (45 lines shown) finds only scattered, purpose-specific uses: `QueryService.get_columns` (HEAD route, names), `outputs/dt/pandas.py` (`infer_objects` + `convert_dtypes` when building the output DataFrame), `interfaces/databases/bigquery.py` (`column_types` from the BigQuery schema, used for JSON columns), writers using `select_dtypes` (excel: tz-aware datetimes; describe writer), multi-query sources calling `df.infer_objects()`, `multi/destinations/table.py` (CREATE TABLE derived from DataFrame dtypes) and `multi/operators/filter/flt.py`. There is no central "dtype -> logical type" function to feed a CSDL builder; the closest precedents are `multi/destinations/table.py` (dtype -> SQL type) and `provider.describe_columns()` (FC-038).

## Citations

- path: `querysource/outputs/dt/pandas.py`
  lines: 42-44
  symbol: `infer_objects / convert_dtypes`
  excerpt: |
    querysource/outputs/dt/pandas.py:42:            df.infer_objects()
    querysource/outputs/dt/pandas.py:43:            df.convert_dtypes(
    querysource/outputs/dt/pandas.py:44:                infer_objects=True,

- path: `querysource/interfaces/databases/bigquery.py`
  lines: 78-92
  symbol: `column_types (BigQuery schema)`
  excerpt: |
    querysource/interfaces/databases/bigquery.py:78:                column_types = {}
    querysource/interfaces/databases/bigquery.py:88:                        column_types = {
    querysource/interfaces/databases/bigquery.py:92:                            col for col, dtype in column_types.items() if dtype == "JSON"

- path: `querysource/queries/multi/destinations/table.py`
  lines: 428,644
  symbol: `CREATE TABLE from DataFrame dtypes`
  excerpt: |
    querysource/queries/multi/destinations/table.py:428:        emits ``CREATE TABLE`` derived from the DataFrame dtypes. The
    querysource/queries/multi/destinations/table.py:644:                obj_cols = df.select_dtypes(include=["object", "string"]).columns

- path: `querysource/outputs/writers/excel.py`
  lines: 33
  symbol: `datetimetz handling`
  excerpt: |
    querysource/outputs/writers/excel.py:33:        for col in self.data.select_dtypes(include=['datetimetz']).columns:

- path: `querysource/queries/multi/operators/filter/flt.py`
  lines: 94-107
  symbol: `select_dtypes by kind`
  excerpt: |
    querysource/queries/multi/operators/filter/flt.py:94:            u = self.data.select_dtypes(include=["object", "string"])
    querysource/queries/multi/operators/filter/flt.py:97:            u = self.data.select_dtypes(include=["Int64"])
    querysource/queries/multi/operators/filter/flt.py:102:            u = self.data.select_dtypes(include=["float64"])
    querysource/queries/multi/operators/filter/flt.py:107:            u = self.data.select_dtypes(include=["datetime", "datetimetz"])

- path: `querysource/handlers/service.py`
  lines: 446
  symbol: `QueryService.get_columns`
  excerpt: |
    querysource/handlers/service.py:446:    async def get_columns(self, request):

## Notes

- `querysource/queries/multi/operators/filter/flt.py` is the `flt.py` named by the brief: it belongs to the MultiQuery `Filter` operator (in-memory pandas masks, see docs/FILTER_OPERATORS.md L91-107), not to the single-slug path; the single-slug URL front-end uses `querysource/qsurl/residual.py` (FC-007). `transforms.py` = `querysource/types/dt/transforms.py` (DataFrame transforms, matched at L1944).
- A pandas -> Edm mapper for inferred schemas (and its caching) is net-new work.

[citation-check: stale] querysource/outputs/dt/pandas.py:42-44 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/interfaces/databases/bigquery.py:78-92 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/queries/multi/destinations/table.py:428,644 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/outputs/writers/excel.py:33 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/queries/multi/operators/filter/flt.py:94-107 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/handlers/service.py:446 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
