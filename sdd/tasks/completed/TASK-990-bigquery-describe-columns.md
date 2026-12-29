# TASK-990: BigQuery typed describe_columns without execution

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-989
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 11 (AC12). `SchemaResolver._describe` needs typed columns for BigQuery slugs; `bigqueryProvider` only has `columns()`, which executes `LIMIT 0` and returns names. This task adds `describe_columns` using a dry run.

---

## Scope

- Read the asyncdb BigQuery driver to choose the dry-run call (unverified item below) and record the finding in the Completion Note.
- Implement `bigqueryProvider.describe_columns() -> list[dict]` returning `[{"name", "type"}]` without executing or fetching results.
- Unit test with a stubbed connection: `test_bigquery_describe_columns`.

**NOT in scope**: the Edm mapping of BigQuery type names (TASK-983 lower-cases names; `INT64`, `NUMERIC`, `TIMESTAMP`, `DATETIME`, `DATE`, `BOOL`, `FLOAT64`, `STRING`, `BYTES` already map), live BigQuery tests.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/providers/bigquery.py` | MODIFY | Add describe_columns |
| `tests/providers/test_bigquery_describe_columns.py` | CREATE | Unit test with a stub connection |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from querysource.exceptions import ParserError          # verified: querysource/providers/bigquery.py:11
from querysource.providers.bigquery import bigqueryProvider   # verified: querysource/providers/bigquery.py:19
```

### Existing Signatures to Use
```python
# querysource/providers/bigquery.py
class bigqueryProvider(sqlProvider):                      # line 19
    capabilities = ...                                    # line 28 (edited by TASK-989)
    async def columns(self):                              # line 51 — executes f"{self._query} LIMIT 0", reads stmt.schema names
        # async with await self._connection.connection() as conn:   stmt, _ = await conn.execute(...)
    def accepts(self) -> str:                             # line 65

# querysource/providers/pg.py:64-89 — the contract to match
async def describe_columns(self) -> list[dict]:
    # returns [] when not self._query ; [{"name": a.name, "type": <type name>}] ; raises ParserError on AttributeError
# querysource/providers/abstract.py:307   BaseProvider.describe_columns (names only, type None)
# querysource/interfaces/databases/bigquery.py:78-95  builds column_types from a result schema (nearest existing code)
```

### Does NOT Exist
- ~~`bigqueryProvider.describe_columns`~~ — added here
- ~~a verified dry-run API on the asyncdb BigQuery driver~~ — **(unverified — check before use)**: inspect the installed driver (`python -c "import asyncdb.drivers.bigquery as m; print(m.__file__)"`) for a `dry_run` option or direct access to the `google.cloud.bigquery.Client` (`QueryJobConfig(dry_run=True, use_query_cache=False)` → `job.schema`)
- ~~`conn.prepare` on BigQuery~~ — not known to exist; do not assume the PostgreSQL call

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "querysource/providers/bigquery.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/providers/test_bigquery_describe_columns.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:querysource/providers/bigquery.py#bigqueryProvider",
    "sym:querysource/providers/pg.py#pgProvider.describe_columns"
  ]
}
```

---

## Implementation Notes

- The Google client is synchronous: run a direct client call with `asyncio.get_running_loop().run_in_executor` or the driver's own async wrapper; never block the loop.
- If the driver offers no dry run and no client access, fall back to `LIMIT 0` schema types **only if** that executes zero bytes billed; otherwise stop and report — AC12 forbids executing the query.
- Return BigQuery type names as given (upper-case); the Edm map lower-cases.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Inspect the driver and decide the call — *why*: the spec leaves this unverified on purpose.
2. Add the method after `columns()` — *why*: same neighbourhood, unique anchor.
3. Write the stubbed test asserting no `execute`/`query` call happens.

### `querysource/providers/bigquery.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def accepts(self) -> str:' querysource/providers/bigquery.py)
# BEFORE — insert above `    def accepts(self) -> str:` (verified: querysource/providers/bigquery.py:65)
    async def describe_columns(self) -> list[dict]:
        """Typed columns from a dry run of the rendered query; never executes it.

        Returns:
            ``[{'name': <column>, 'type': <BigQuery type name>}]``, or ``[]`` when there is no query.

        Raises:
            ParserError: When the statement cannot be described.
        """
        if not self._query:
            return []
        try:
            async with await self._connection.connection() as conn:
                # FILL IN: obtain the dry-run schema through the call chosen in step 1 — bounded by
                # AC12 (no execution, no result fetch) and by the non-blocking rule.
                schema = []
            return [{"name": field.name, "type": getattr(field, "field_type", None)} for field in schema]
        except AttributeError as ex:
            raise ParserError(
                f"Invalid Query or Column for query: {self._query}"
            ) from ex
```
**Why**: Same contract and error mapping as `pgProvider.describe_columns` so `SchemaResolver._describe` treats both alike. `field_type` is the attribute of `google.cloud.bigquery.SchemaField`; confirm it during step 1.

### FILL IN checklist
- [ ] driver inspection and the dry-run call
- [ ] `tests/providers/test_bigquery_describe_columns.py` — stub connection exposing only the dry-run path

---

## Acceptance Criteria

- [ ] Returns `[{"name", "type"}]` for a stubbed dry-run schema.
- [ ] Returns `[]` without a rendered query.
- [ ] The stub records no execute or result-fetch call.
- [ ] An undescribable statement raises `ParserError`.
- [ ] The Completion Note states which driver call is used.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/providers/test_bigquery_describe_columns.py -q`

---

## Test Specification

```python
# tests/providers/test_bigquery_describe_columns.py
from types import SimpleNamespace
import pytest
from querysource.providers.bigquery import bigqueryProvider

class _Conn:
    def __init__(self, schema): self.schema, self.calls = schema, []
    async def __aenter__(self): return self
    async def __aexit__(self, *exc): return False
    # FILL IN: expose exactly the dry-run entry point chosen in step 1; record every other call in self.calls

async def test_bigquery_describe_columns():
    provider = bigqueryProvider.__new__(bigqueryProvider)
    provider._query = "SELECT 1 AS a"
    # FILL IN: attach a _connection whose connection() coroutine returns _Conn([...SchemaField-like...])
    # assert await provider.describe_columns() == [{"name": "a", "type": "INT64"}] and no execute call

# also: test_no_query_returns_empty, test_undescribable_raises_parser_error
```

---

## Agent Instructions

1. Work in the FEAT-188 feature worktree
   (`parrot sdd worktree ensure --slug querysource-powerbi --feature-id FEAT-188`), never on `dev`.
2. Read the spec section named in Context. Check every `Depends-on` task is `done` in
   `sdd/tasks/index/querysource-powerbi.json`.
3. Re-verify the Codebase Contract before writing code; if something moved, fix the contract first.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands.
5. Stage only the files this task lists. Close with
   `parrot sdd task close TASK-990 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-990
- Feature: querysource-powerbi
- Implementation SHA: b8f7719ae9a3d6b0d12860188744a40b93044ae7
- Closed at (UTC): 2026-12-29T14:15:23+00:00
- Fix commits: 8e3c94666596d0e66fa851160d1f1b50f3190646

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| driver_call | google.cloud.bigquery Client.query with QueryJobConfig(dry_run=True, use_query_cache=False), then job.schema, run in an executor |
| merge_tier | after the review fix: only the 2 failures and 8 errors of issue:3b86ce370b7e remain |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 141s · Tokens: n/a |
