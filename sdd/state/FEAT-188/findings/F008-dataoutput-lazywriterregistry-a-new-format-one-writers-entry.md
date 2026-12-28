---
id: F008
query_id: "Q029"
type: read
intent: "Output dispatch: DataOutput / resolve_writer / content types."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-008]
---

# F008 — DataOutput + LazyWriterRegistry: a new format = one WRITERS entry + one mime_formats entry + a writer module

## Summary

`querysource/outputs/output.py`: `WRITERS` is a `LazyWriterRegistry` (dict) mapping format key -> `"<submodule>:<Class>"` spec, lazily imported from `querysource.outputs.writers`; `resolve_writer(ctype)` falls back to json for unknown keys. `DataOutput(request, query, ctype, slug, filename=, download=, writer_options=)` picks compression from `X-Encoding`/`Accept-Encoding`, instantiates the writer and calls `writer.get_result()` then `writer.get_response()`. Error mapping is fixed: `QSUrlError` re-raised (400 by the handler), empty data -> 204 No Content with `x-status` headers, `StatementError` -> 404, `DriverError/QueryException` -> 400, anything else -> 500. Content types come from `querysource/types/__init__.py` (`mime_types` header->format, `mime_formats` format->MIME, `mime_supported`).

## Citations

- path: `querysource/outputs/output.py`
  lines: 26-62
  symbol: `LazyWriterRegistry.__getitem__`
  excerpt: |
            value = dict.__getitem__(self, ctype)
            if not isinstance(value, str):
                return value
            try:
                submodule, class_name = value.split(":", 1)
                module = import_module(f".{submodule}", _WRITERS_PACKAGE)
                cls = getattr(module, class_name)
    # (excerpt = lines 50-56)

- path: `querysource/outputs/output.py`
  lines: 78-101
  symbol: `WRITERS`
  excerpt: |
    WRITERS: LazyWriterRegistry = LazyWriterRegistry({
        "json": "json:jsonWriter",
        "table": "table:TableWriter",
        "txt": "txt:TXTWriter",
        "plain": "txt:TXTWriter",
        "csv": "csv:CSVWriter",
        "tsv": "tsv:TSVWriter",
    # (excerpt = lines 78-84)

- path: `querysource/outputs/output.py`
  lines: 104-124
  symbol: `resolve_writer`
  excerpt: |
        if ctype not in WRITERS:
            _logger.warning(f'Invalid Writer {ctype}, default to JSON.')
            return WRITERS['json']
        return WRITERS[ctype]
    # (excerpt = lines 121-124)

- path: `querysource/outputs/output.py`
  lines: 130-160
  symbol: `DataOutput.__init__`
  excerpt: |
            if compression := request.headers.get('X-Encoding', None):
                self._compression = compression
            elif compression := request.headers.get('Accept-Encoding', None):
                self._compression = compression
            else:
                self._compression = None
    # (excerpt = lines 143-148)

- path: `querysource/outputs/output.py`
  lines: 269-296
  symbol: `DataOutput.response`
  excerpt: |
                wt = resolve_writer(self.format)
                writer = wt(
                    request=self.request,
                    resultset=self.query,
                    filename=self.filename,
                    response_type=self.response_type,
                    download=self.download,
                    compression=self._compression,
                    ctype=self.format,
                    **self.writer_options
    # (excerpt = lines 272-281)

- path: `querysource/outputs/output.py`
  lines: 284-296
  symbol: `DataOutput.response (empty -> 204)`
  excerpt: |
                except QSUrlError:
                    raise  # FEAT-152: the qsurl handler answers 400 with the structured detail
                except (NoDataFound, DataNotFound) as err:
                    _msg = f"{err!s}" if DEBUG else "Data not found"
                    headers = {
                        'x-status': 'Empty Result',
                        'x-message': _msg
                    }
                    return self.no_content(
                        headers=headers
    # (excerpt = lines 286-295)

- path: `querysource/types/__init__.py`
  lines: 29-36
  symbol: `mime_formats`
  excerpt: |
    mime_formats = {
        'plain': 'text/plain',
        'raw': 'text/plain',
        'json': 'application/json',
        'table': 'application/json',
        'dt': 'application/json',
        'txt': 'text/plain',
        'object': 'application/octet-stream',

- path: `querysource/types/__init__.py`
  lines: 63-66
  symbol: `mime_supported`
  excerpt: |
    mime_supported = {
        'text/plain': 'txt',
        'application/json': 'json',
        'application/octet-stream': 'pickle',

- path: `querysource/handlers/abstract.py`
  lines: 68-80
  symbol: `AbstractHandler.format (negotiation)`
  excerpt: |
            f = None
            try:
                if accept := request.headers.get('Content-Type'):
                    f = mime_types[accept]
                elif accept := request.headers.get('Accept'):
                    f = mime_types[accept]
            except KeyError:
                pass
            if ctype is not None:  # Ctype passed by user:
                if ctype in mime_formats:
    # (excerpt = lines 68-77)

## Notes

- Adding a serializer the "house" way: (1) `querysource/outputs/writers/odata.py` with an `AbstractWriter` subclass, (2) `'odata': "odata:ODataWriter"` in `WRITERS`, (3) `'odata': 'application/json'` in `mime_formats`. The writer receives `request` and `**writer_options`, so `@odata.context`, `@odata.nextLink` and `@odata.count` values can be passed through `writer_options`.
- `AbstractHandler.format` reads `Content-Type` BEFORE `Accept` and looks the raw header up in `mime_types` by exact string: Power Query's `Accept: application/json;odata.metadata=minimal;q=1.0,...` will not match any key (KeyError swallowed -> `f=None`). The OData handler should force the format rather than negotiate.
- `DataOutput.response` returns 204 on empty data: wrong for OData (must be 200 with `value: []`).
- There is no streaming/chunked row serialization for JSON: the full result set is materialised (`self._json.dumps(self.data)`), which matters for Power BI full-table refreshes — pagination via `@odata.nextLink` is the mitigation.
