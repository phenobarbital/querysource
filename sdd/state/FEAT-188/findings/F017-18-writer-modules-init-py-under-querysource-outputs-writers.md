---
id: F017
query_id: "Q030"
type: tree
intent: "List writers to find the JSON writer to model the OData serializer on."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-017]
---

# F017 — 18 writer modules (+ __init__.py) under querysource/outputs/writers; jsonWriter is the model for an OData serializer

## Summary

`querysource/outputs/writers/` holds 18 writer modules + `__init__.py` (abstract, bokeh, clustering, csv, describe, eda, excel, html, json, pdf, pickle, plotly, profiling, report, table, tsv, txt, xml). `jsonWriter` (`json.py`) is the minimal one: class attrs `mimetype='application/json'`, `extension='.json'`, `ctype='json'`, `output_format='iter'` and a single `get_response()` that dumps `self.data` (list of records, DataFrame -> `to_dict(orient='records')`) with `DefaultEncoder`. The base `AbstractWriter` owns execution (`get_result()` calls `query.query(output_format=...)`), response construction and compression.

## Citations

- path: `querysource/outputs/writers`
  lines: n/a
  symbol: `(tree)`
  excerpt: |
    querysource/outputs/writers/: abstract.py bokeh.py clustering.py csv.py describe.py eda.py excel.py
    html.py __init__.py json.py pdf.py pickle.py plotly.py profiling.py report.py table.py tsv.py txt.py xml.py
    querysource/outputs/: destinations/ dt/ tables/ writers/ __init__.py output.py

- path: `querysource/outputs/writers/json.py`
  lines: 7-11
  symbol: `jsonWriter`
  excerpt: |
    class jsonWriter(AbstractWriter):
        mimetype: str = 'application/json'
        extension: str = '.json'
        ctype: str = 'json'
        output_format: str = 'iter'

- path: `querysource/outputs/writers/abstract.py`
  lines: 29-38
  symbol: `AbstractWriter (class attrs)`
  excerpt: |
    class AbstractWriter(ABC):
        """AbstractWriter.
    
        Description: Abstract class for defining Output Writers.
        """
        mimetype: str = 'text/plain'
        extension: str = '.txt'
        default_format: str = 'json'
        ctype: str = 'txt'
        output_format: str = 'native'

- path: `querysource/outputs/writers/abstract.py`
  lines: 294-299
  symbol: `AbstractWriter.get_result`
  excerpt: |
        async def get_result(self):
            try:
                if isinstance(self.query, AbstractQuery):
                    self.data, error = await self.query.query(
                        output_format=self.output_format
                    )

- path: `querysource/outputs/writers/abstract.py`
  lines: 332-333
  symbol: `AbstractWriter.get_result (empty -> DataNotFound)`
  excerpt: |
                if check_empty(self.data):
                    raise DataNotFound('Data not Found')

- path: `querysource/outputs/writers/abstract.py`
  lines: 94-103
  symbol: `AbstractWriter.response (hard-coded Content-Type)`
  excerpt: |
            if response_type == 'web':
                response = Response(
                    text=data,
                    status=200,
                    headers={
                        'Pragma': "public",  # required,
                        'Expires': '0',
                        'Connection': 'keep-alive',
                        'Cache-Control': 'must-revalidate, post-check=0, pre-check=0',
                        'Content-Type': 'application/json',

## Notes

- `AbstractWriter.response('web')` hard-codes `Content-Type: application/json` (L103) and `get_result` raises `DataNotFound` on an empty result, which `DataOutput.response` turns into HTTP 204 (FC-008). OData needs `application/json;odata.metadata=minimal`, an `OData-Version: 4.0` header and a 200 `{"value": []}` for empty sets — an OData writer must override both, or the OData handler must build its own response from `await query.query(...)` instead of going through `DataOutput`.
- An `xml.py` writer exists (`xml:XMLWriter`) — generic data-to-XML, not CSDL.
