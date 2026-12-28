# HOTFIX-multiquery-preflight-2: Authorise stored pipelines before execution over HTTP

**Brief**: `sdd/briefs/multiquery-preflight.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-multiquery-preflight-1
**Assigned-to**: claude-code

---

## Context

The HTTP preflight sees only the request body, so a slug request is not authorised (P1), and inline raw children are
missed (P6).

## Scope

- Check `slug:execute` on the parent slug **before** loading its definition.
- Add an optional `authorize` callback to `MultiQS`, awaited once with the loaded pipeline, right after
  `_preflight_principal()` and before any child, file or source starts.
- In the handler, pass a callback for slug requests that checks child slugs, files, raw SQL and write access.
- Detect raw SQL children in inline pipelines too.
- Let `web.HTTPException` pass through the handler's error mapping.
- Write the tests.

**NOT in scope**: grants for `sources` or for other `Output` types; passing a principal to children; policy files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/multi/__init__.py` | MODIFY | `authorize` parameter and its call |
| `querysource/handlers/multi.py` | MODIFY | Parent check, callback, raw detection, exception passthrough |
| `tests/handlers/test_multiquery_stored_preflight.py` | CREATE | Handler and MultiQS tests |

## Codebase Contract (Anti-Hallucination)

```python
# querysource/handlers/multi.py (origin/main 2abc0a23)
from ..queries.multi import WRITE_DESTINATIONS, _declares_hooks, _output_step_names   # already imported
async def _preflight_multiquery(self, request, slugs, files, has_raw_query, *, write_access=False)   # line 32
async def _preflight_multiquery_owned(self, request, slugs, files, has_raw_query)                    # line 122
_queries = {}                                  # line 411, slug branch
_has_raw = bool(                               # line 469
slugs=list((_queries or {}).keys()),           # line 477
_owned_slugs = [                               # line 496
definition=request.get('qs_definition'),       # line 526, last MultiQS(...) argument
except DataNotFound as dnf:                    # line 530, first except of qs.query()

# querysource/queries/multi/__init__.py
identity_context: "SourceIdentityContext | None" = None,   # line 246, last named __init__ parameter
self._identity_context = identity_context                  # line 290
await self._preflight_principal()                          # line 584 before HOTFIX-multiquery-preflight-1
```

- Both preflights already do nothing when `app["security"]` is absent, and answer 404 on denial or missing session.
- `_preflight_multiquery_owned` skips when `qs_tenant_registry` is absent, so the parent needs both checks.
- `self._principal` and `request=` are not passed on this path. Do not add them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/queries/multi/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "querysource/handlers/multi.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_multiquery_stored_preflight.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/queries/multi/__init__.py#MultiQS.__init__",
    "sym:querysource/queries/multi/__init__.py#MultiQS.query",
    "sym:querysource/handlers/multi.py#QueryHandler.query",
    "sym:querysource/handlers/multi.py#QueryHandler._preflight_multiquery",
    "sym:querysource/handlers/multi.py#QueryHandler._preflight_multiquery_owned"
  ]
}
```

## Implementation Blueprint

`MultiQS`: add keyword-only `authorize: Callable[[dict, dict, dict], Awaitable[None]] | None = None`, store it as
`self._authorize`, and after `await self._preflight_principal()`:

```python
        if self._authorize is not None:
            # Same objects that run below: nothing is re-read between check and use.
            await self._authorize(self._queries or {}, self._files or {}, self._options or {})
```

Handler:

```python
def _has_raw_child(queries: object) -> bool:
    """True when any entry carries inline SQL instead of a stored slug."""
    return isinstance(queries, dict) and any(
        isinstance(cfg, dict) and "query" in cfg and not cfg.get("slug") for cfg in queries.values()
    )

    async def _authorize_pipeline(
        self, request: web.Request, queries: dict, files: dict, options: dict
    ) -> None:
        """Check every resource of a loaded pipeline; raise web.HTTPNotFound on the first denial."""
        slugs = [cfg["slug"] for cfg in queries.values() if isinstance(cfg, dict) and cfg.get("slug")]
        has_raw = _has_raw_child(queries)
        await self._preflight_multiquery(
            request, slugs=slugs, files=list(files), has_raw_query=has_raw,
            write_access=bool(
                _output_step_names(options.get("Output")) & WRITE_DESTINATIONS
                or any(_declares_hooks(cfg) for cfg in queries.values())
            ),
        )
        await self._preflight_multiquery_owned(
            request, slugs=slugs, files=list(files), has_raw_query=has_raw
        )
```

In `query`:

1. Line 469: also set `_has_raw` when `_has_raw_child(_queries)`.
2. Line 477: `slugs=[slug] if slug else list((_queries or {}).keys())`.
3. Line 496: `_owned_slugs = [slug]` for a slug request; unchanged for inline.
4. Line 526: pass `authorize=functools.partial(self._authorize_pipeline, request) if slug else None`.
5. Before line 530: `except web.HTTPException: raise`.

## Acceptance Criteria

- [x] v3, denied parent: 404, and `MultiQS` is never built.
- [x] Allowed parent with one denied child, file, raw or write grant: 404, and no source starts.
- [x] Everything allowed: same result as before.
- [x] Stored `TableDelete`, `ExecuteSQL` and hooks each require `datasource:use` on `pg_admin`.
- [x] Inline raw child requires `raw_query:execute`.
- [x] Denial answers 404, not 500.
- [x] No `app["security"]`: no checks. Scheduler `MultiQS(slug=...)`: unchanged.
- [x] The tests fail without the change.
- [x] `ruff check` is clean on the three files.

## Validation Commands

- `pytest tests/handlers/test_multiquery_stored_preflight.py -q`
- `pytest tests/handlers/test_multiquery_pbac_smoke.py -q`
- `pytest tests/test_multiquery_hooks_gate_http.py -q`
- `pytest tests/test_multiquery_write_gate_http.py -q`
- `pytest tests/multi/test_multiqs_principal.py -q`
- `pytest tests/auth/test_service_apikey.py -q`
- `pytest tests/tenants/test_tenant_policy_preflight.py -q`

## Test Specification

Build the handler as `tests/test_multiquery_hooks_gate_http.py` does (`QueryHandler.__new__` with mocks), but do not
mock the preflights: use a guardian whose `filter_resources` denies chosen names. Use a real `MultiQS` with a
preloaded definition and a patched `ThreadQuery` to prove that nothing starts.

## Completion Note

Parent slug checked before its definition is loaded; `MultiQS` awaits `authorize` with the loaded pipeline before any source starts; inline raw children now need `raw_query:execute`; denials keep their 404. 17 tests on the production v3 routes with the real navigator-auth evaluator; 10 fail against the previous code. Granted runs are verified up to dispatch, not against a real database. Full suite: the same 12 failures with and without the change (parquet S3/GCS, qsurl perf, semantic wiring, OTLP export, mixed offsets). ruff clean.
