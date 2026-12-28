---
id: F036
query_id: "Q025-F1"
type: read
intent: "Follow-up: where QS applies the ResidualPlan and the QSURL_MAX_RESIDUAL_ROWS guard."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FC-036]
---

# F036 — QS accepts residual= and applies it after fetch (and after cache hit), guarded by QSURL_MAX_RESIDUAL_ROWS

## Summary

`QS.__init__(slug, conditions, request, loop, *, tenant, definition, principal, residual, **kwargs)` stores `self._residual`. `QS._apply_residual(result)` returns the result untouched when there is no plan; otherwise it raises `QSUrlError("cost")` if `len(result) > conf.QSURL_MAX_RESIDUAL_ROWS` (checked before any DataFrame is built), calls `residual.apply`, and raises `DataNotFound` when the plan leaves zero rows. It is invoked in both paths of the query method: on a cache hit (L531) and after a provider fetch (L613) — the cache stores the PUSHDOWN result (saved at L610 before the residual is applied), so different residual filters over the same pushdown share one cache entry.

## Citations

- path: `querysource/queries/qs.py`
  lines: 58-70
  symbol: `QS.__init__`
  excerpt: |
                slug: str = '',
                conditions: dict = None,
                request: web.Request = None,
                loop: asyncio.AbstractEventLoop = None,
                *,
                tenant: str | None = None,
                definition: "LoadedDefinition | None" = None,
                principal: "QSPrincipal | None" = None,
                residual: "ResidualPlan | None" = None,
                **kwargs
    # (excerpt = lines 60-69)

- path: `querysource/queries/qs.py`
  lines: 131-154
  symbol: `QS._apply_residual`
  excerpt: |
            if self._residual is None or self._residual.is_empty():
                return result
            from .. import conf  # read at call time: tests monkeypatch conf.QSURL_MAX_RESIDUAL_ROWS
            from ..qsurl import residual
            from ..qsurl.errors import QSUrlError
            n = len(result)
            if n > conf.QSURL_MAX_RESIDUAL_ROWS:
                raise QSUrlError(
                    "cost",
                    f"residual stage over {n} rows exceeds "
    # (excerpt = lines 139-148)

- path: `querysource/queries/qs.py`
  lines: 151-154
  symbol: `QS._apply_residual (empty -> DataNotFound)`
  excerpt: |
            out = residual.apply(result, self._residual)
            if not len(out):
                raise DataNotFound("qsurl: empty result after residual filter")
            return out

- path: `querysource/queries/qs.py`
  lines: 528-532
  symbol: `QS query (cache-hit path)`
  excerpt: |
                    else:
                        if self._request is not None:
                            self._request["qs_cache_status"] = "hit"
                        self._result = self._apply_residual(result)
                        return await self._output_format(self._result, error)  # pylint: disable=W0150

- path: `querysource/queries/qs.py`
  lines: 608-613
  symbol: `QS query (provider path: save_cache then residual)`
  excerpt: |
                if self.is_cached is True and cache_key is not None:
                    try:
                        self.save_cache(cache_key, result)
                    except Exception:
                        pass
                self._result = self._apply_residual(self._result)

- path: `querysource/queries/qs.py`
  lines: 121-126
  symbol: `QS.__init__ (QueryConnection)`
  excerpt: |
            lazy = kwargs.pop('lazy', True)
            ### Connection is always one single object (singleton)
            self.connection = QueryConnection(
                lazy=lazy,
                loop=self._loop
            )

## Notes

- Empty-after-residual raises `DataNotFound` -> HTTP 204 through `DataOutput` (FC-008); OData must return 200 with an empty `value` array.
- `self._timeout = 360000` is hard-coded (L83).
- QS is constructed with `principal=` for request-less identity (FC-010) and `definition=` to avoid reloading the stored definition (`request['qs_definition']`).
- The name of the method containing L531/L613 was not read (only the two call sites).
