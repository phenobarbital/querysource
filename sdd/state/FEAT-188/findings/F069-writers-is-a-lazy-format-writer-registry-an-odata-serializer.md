---
id: F069
query_id: "Q005"
type: wiki_page
intent: "Output writers registry and resolve_writer — where an OData JSON serializer fits (brief §5.2)."
executed_at: 2026-12-27T23:34:54Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FW-005]
---

# F069 — WRITERS is a lazy format→writer registry; an OData serializer is one new entry plus a writer module

## Summary

querysource/outputs/output.py defines `WRITERS: LazyWriterRegistry`, a dict of `"<format>": "<submodule>:<ClassName>"` specs resolved lazily from `querysource.outputs.writers.<submodule>` (json, table, txt/plain, csv, tsv, excel/xls/xlsx/xlsm/ods, html, bokeh, plotly, pickle, report, pdf, xml). `resolve_writer(ctype)` (L104-124) returns the class and silently falls back to the json writer with a warning for an unregistered format. `DataOutput` (L126-366) is the router: it derives compression/stream mode from `X-Encoding`/`Accept-Encoding`, and `response()` (L269-366) instantiates the writer with `request, resultset, filename, response_type, download, compression, ctype, **writer_options` and awaits `writer.get_result()`. An OData JSON serializer therefore fits as a new `AbstractWriter` subclass registered under a new key (e.g. `"odata"`), chosen by the OData handler passing `ctype`. Caveats: `DataOutput.response` turns empty results into a 204 with `x-status` headers and errors into `build_error_payload` JSON — both differ from what an OData client expects (`200 {"value": []}` and the OData error envelope).

## Citations

- path: `querysource/outputs/output.py`
  lines: 26-75
  symbol: `LazyWriterRegistry`
  wiki_page_id: `querysource::sym:querysource/outputs/output.py#LazyWriterRegistry`
  excerpt: |
    """Format → writer registry; stored values are specs or writer classes.
    Reads (``[]`` and ``get``) always return a class: a ``str`` spec is imported
    from ``querysource.outputs.writers.<submodule>`` on first access and cached"""

- path: `querysource/outputs/output.py`
  symbol: `WRITERS`
  wiki_page_id: `querysource::file:querysource/outputs/output.py`
  excerpt: |
    WRITERS: LazyWriterRegistry = LazyWriterRegistry({
        "json": "json:jsonWriter",
        "table": "table:TableWriter",
        "csv": "csv:CSVWriter",
        ...
        'pdf': "pdf:PDFWriter",
        'xml': "xml:XMLWriter",
    })

- path: `querysource/outputs/output.py`
  lines: 104-124
  symbol: `resolve_writer`
  wiki_page_id: `querysource::sym:querysource/outputs/output.py#resolve_writer`
  excerpt: |
    if ctype not in WRITERS:
        _logger.warning(f'Invalid Writer {ctype}, default to JSON.')
        return WRITERS['json']
    return WRITERS[ctype]

- path: `querysource/outputs/output.py`
  lines: 269-366
  symbol: `DataOutput.response`
  wiki_page_id: `querysource::sym:querysource/outputs/output.py#DataOutput.response`
  excerpt: |
    wt = resolve_writer(self.format)
    writer = wt(request=self.request, resultset=self.query, filename=self.filename,
        response_type=self.response_type, download=self.download,
        compression=self._compression, ctype=self.format, **self.writer_options)
    try:
        await writer.get_result()
    except QSUrlError:
        raise  # FEAT-152: the qsurl handler answers 400 with the structured detail
    except (NoDataFound, DataNotFound) as err:
        ... return self.no_content(headers=headers)

- path: `querysource/outputs/output.py`
  lines: 126-366
  symbol: `DataOutput`
  wiki_page_id: `querysource::sym:querysource/outputs/output.py#DataOutput`
  excerpt: |
    def __init__(self, request: web.Request, query: Union[AbstractQuery, DataFrame, list],
                 ctype: str = 'json', slug: str = None, **kwargs) -> None:

- path: `querysource/outputs/writers/describe.py`
  lines: 53-127
  symbol: `DescribeWriter.get_response`
  wiki_page_id: `querysource::sym:querysource/outputs/writers/describe.py#DescribeWriter.get_response`
  score: 0.88
  excerpt: |
    (pandas statistics writer; its registry entry `describe` is commented out in WRITERS)

## Notes

- `DataOutput` accepts `query` as `AbstractQuery | DataFrame | list`, so a handler may also hand it an already-materialised frame.
- Implicit tenant artifact naming (TASK-731) only affects `filename`; irrelevant for an inline JSON feed.
- `@odata.nextLink`/`@odata.count` need values (request URL, total) that the current writer constructor signature does not carry except through `writer_options`.
- [cross-lane: type=read, intent=querysource/outputs/writers/abstract.py and json.py: AbstractWriter contract (get_result / get_response), how the resultset becomes rows/DataFrame, streaming vs web response]

[citation-check: stale] querysource/outputs/output.py:126-366 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] querysource/outputs/writers/describe.py:53-127 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
