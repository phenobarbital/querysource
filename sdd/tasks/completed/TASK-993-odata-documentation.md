# TASK-993: OData documentation, environment example and changelog

**Feature**: FEAT-188 — QuerySource OData v4 endpoint for Power BI
**Spec**: `sdd/specs/querysource-powerbi.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-989, TASK-990, TASK-992
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 13 and §10 (AC14). The repository has no `wiki/` tree: documentation lives in `docs/`.

---

## Scope

- Write `docs/ODATA.md`: endpoint reference, how to expose a slug (`attributes.odata` with key or `stable_order`, partition column, time zone), the three credentials with a working example for each key mode, Entra app registration (Application ID URI = `ODATA_RESOURCE_URI`, scope `user_impersonation`, pre-authorised client IDs, single tenant), tenant-bound account linking, incremental refresh with the `_date` column, raw SQL exclusion, unique ordering and limits during concurrent writes, the API-key replacement sequence (and the navigator-auth FEAT-144 rotation call once released), and the support matrix copied from `sdd/state/FEAT-188/spike-results.md`.
- Update `docs/QSURL.md`: provider capability table (`range` for PostgreSQL and BigQuery) and the duplicate-condition rule.
- Append the seven `ODATA_*` settings to `docs/env.example` with empty or default values, no real host or tenant.
- Add the `Unreleased` entry to `CHANGES.rst`.
- Add `tests/odata/test_docs.py` checking the pages mention every setting and every route.

**NOT in scope**: the connector README (TASK-979), navigator-auth documentation (FEAT-144).

**Orchestrator note (2026-12-29)**: the owner DEFERRED the Power Query connector (TASK-979, issue:4bdf93ac4ddf).
`connectors/powerbi/` does not exist: do not link to it, whatever the blueprint says. The "Navigator OAuth through
the custom connector" section states that the connector is not available yet, names that issue, says it would need an
on-premises data gateway and claims no support. Basic sign-in on this endpoint also needs the unreleased
navigator-auth companion (FEAT-144); the recorded Basic pass was against the spike server only. Entra was not run.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `docs/ODATA.md` | CREATE | Endpoint and setup guide |
| `docs/QSURL.md` | MODIFY | Capability table and duplicate rule |
| `docs/env.example` | MODIFY | ODATA_* settings |
| `CHANGES.rst` | MODIFY | Unreleased entry |
| `tests/odata/test_docs.py` | CREATE | Documentation consistency test |

---

## Codebase Contract (Anti-Hallucination)

> Verified at `8e2b2754` (branch `dev`). Use these imports and signatures verbatim. Verify anything
> not listed here before using it.

### Verified Imports
```python
from pathlib import Path     # verified: tests/qsurl/test_docs.py:5
import pytest                # verified: tests/e2e/test_qs_dry_run.py:14
```

### Existing Signatures to Use
```python
# docs/QSURL.md:169   `unsupported operator, a second condition on an already-used column, `regex`,`  (duplicate-condition rule)
# docs/QSURL.md:173-180  provider capability table (unverified — check before use: confirm the table rows before editing)
# docs/env.example:95    `SALESFORCE_PASSWORD=`   (last entry; append after it)
# CHANGES.rst:1          `Unreleased` heading
# tests/qsurl/test_docs.py — the existing documentation test to mirror
# Settings (TASK-982): ODATA_ENABLED, ODATA_BASE_URL, ODATA_RESOURCE_URI, ODATA_AUTHORIZATION_URI,
#   ODATA_PAGE_SIZE (5000), ODATA_SCHEMA_CACHE_TTL (900), ODATA_NAMESPACE (QuerySource)
# Routes (TASK-992): /odata, /odata/, /odata/$metadata, /odata/{entity_set}, /odata/{entity_set}/$count (501)
```

### Does NOT Exist
- ~~a `wiki/` tree~~ — documentation lives in `docs/`
- ~~per-key scopes~~ — keys act as their owner; do not document scopes
- ~~multi-tenant Entra support~~ — single tenant; a second tenant is exploratory only
- ~~gateway-free Basic refresh as supported~~ — claim it only if `spike-results.md` records a pass

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "docs/ODATA.md",
      "action": "CREATE"
    },
    {
      "path": "docs/QSURL.md",
      "action": "MODIFY"
    },
    {
      "path": "docs/env.example",
      "action": "MODIFY"
    },
    {
      "path": "CHANGES.rst",
      "action": "MODIFY"
    },
    {
      "path": "tests/odata/test_docs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Claim support only for combinations with recorded evidence; list unsupported ones explicitly (AC15).
- No real host, tenant id, key or token in any example; use `api.example.com` and placeholders.
- Write in the style of the existing `docs/QSURL.md`.

---

## Implementation Blueprint

> Write each block to its path nearly verbatim, then complete every `# FILL IN:` marker. Never change
> a signature, class name or file path fixed here.

### Steps (in order)
1. Read `spike-results.md` and the Completion Notes of TASK-989, TASK-990 and TASK-992 — *why*: the documentation states what was actually built and verified.
2. Write `docs/ODATA.md`.
3. Edit the three existing files at their anchors.
4. Write the consistency test.

### `docs/ODATA.md` (CREATE)
```markdown
# OData v4 endpoint for Power BI
## What it exposes
<!-- FILL IN: routes table, read-only scope, unsupported options and their status codes. -->
## Exposing a slug
<!-- FILL IN: attributes.odata example (enabled, name, key or stable_order, partition_column, timezone, columns),
     eligibility rules, raw SQL exclusion, publisher's duty to verify key uniqueness. -->
## Settings
<!-- FILL IN: the seven ODATA_* settings with defaults and the startup validation. -->
## Credentials
### API key
<!-- FILL IN: X-API-KEY header example; Basic-password example and its navigator-auth requirement; ?apikey= is rejected;
     replacement sequence. -->
### Organizational account (Microsoft Entra ID)
<!-- FILL IN: app registration, challenge, account linking by tenant and object id, single tenant. -->
### Navigator OAuth through the custom connector
<!-- FILL IN: pointer to connectors/powerbi/README.md and the gateway requirement. -->
## Paging and ordering
<!-- FILL IN: page size, nextLink, stable order, behaviour under concurrent writes. -->
## Incremental refresh
<!-- FILL IN: RangeStart/RangeEnd, the _date column, half-open windows, what is pushed down. -->
## Support matrix
<!-- FILL IN: copy the recorded results; mark untested combinations as not verified. -->
```
**Why**: The section list is the Module 13 responsibility, one heading per topic.

### `docs/env.example` (MODIFY)
```text
# occurrences: 1 (verified: grep -c '^SALESFORCE_PASSWORD=' docs/env.example — line 95; re-run before editing)
# AFTER — insert below `SALESFORCE_PASSWORD=`

# OData v4 endpoint for Power BI (FEAT-188)
ODATA_ENABLED=false
ODATA_BASE_URL=
ODATA_RESOURCE_URI=
ODATA_AUTHORIZATION_URI=
ODATA_PAGE_SIZE=5000
ODATA_SCHEMA_CACHE_TTL=900
ODATA_NAMESPACE=QuerySource
```
**Why**: Defaults from spec §2; host and tenant values stay empty because each environment injects them.

### `CHANGES.rst` (MODIFY)
```text
# occurrences: re-run `grep -c '^Unreleased' CHANGES.rst` — expected 1 (line 1)
# FILL IN: add one entry under the `Unreleased` heading, in the style of the entries below it:
#   read-only OData v4 endpoint for Power BI (FEAT-188); new `range` pushdown for PostgreSQL and BigQuery.
```
**Why**: The entry format must match the file; read the first 30 lines before writing.

### `docs/QSURL.md` (MODIFY)
```text
# FILL IN: disambiguate — quote the capability-table header row and the PostgreSQL and BigQuery rows
# (near lines 173-180) and the sentence at line 169, then (1) add `range` to those two providers and
# (2) state that a second comparison on one column is merged into a range for providers declaring it.
```
**Why**: The table anchor was not verified at task time, so the block is a disambiguation stub by rule.

### FILL IN checklist
- [ ] every section of `docs/ODATA.md`
- [ ] `docs/QSURL.md` — two edits after quoting the anchors
- [ ] `CHANGES.rst` entry
- [ ] `tests/odata/test_docs.py`

---

## Repository layout (orchestrator note)

QuerySource is a single package at `querysource/` with tests in `tests/`. The `packages/<dist>/` layout in
`AGENTS.md` belongs to another project (issue:165d26edfe5e); `.claude/rules/codebase-conventions.md` applies.
Do not stop for that difference.

---

## Acceptance Criteria

- [ ] `docs/ODATA.md` covers every heading above with a working example for both key modes.
- [ ] Each `ODATA_*` setting appears in `docs/ODATA.md` and `docs/env.example`.
- [ ] `docs/QSURL.md` shows `range` for PostgreSQL and BigQuery and the merged-duplicate rule.
- [ ] `CHANGES.rst` has the entry under `Unreleased`.
- [ ] No real host, tenant, key or token appears.
- [ ] The support matrix matches `spike-results.md`; untested combinations are marked not verified.
- [ ] `ruff check` passes on every Python file this task touches.

---

## Validation Commands

- `pytest tests/odata/test_docs.py -q`
- `pytest tests/qsurl/test_docs.py -q`

---

## Test Specification

```python
# tests/odata/test_docs.py
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ("ODATA_ENABLED", "ODATA_BASE_URL", "ODATA_RESOURCE_URI", "ODATA_AUTHORIZATION_URI",
            "ODATA_PAGE_SIZE", "ODATA_SCHEMA_CACHE_TTL", "ODATA_NAMESPACE")

@pytest.mark.parametrize("name", SETTINGS)
def test_setting_documented(name):
    assert name in (ROOT / "docs" / "ODATA.md").read_text()
    assert name in (ROOT / "docs" / "env.example").read_text()

def test_routes_documented():
    text = (ROOT / "docs" / "ODATA.md").read_text()
    for route in ("/odata/$metadata", "/odata/{entity_set}", "$count"):
        assert route in text

# also: test_qsurl_doc_lists_range, test_changelog_has_entry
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
   `parrot sdd task close TASK-993 querysource-powerbi verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-993
- Feature: querysource-powerbi
- Implementation SHA: c1dd8ed5d0394bf38d7b6f76cfe5acc0435b7923
- Closed at (UTC): 2026-12-29T18:30:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| close | connector README omitted (TASK-979 deferred); Entra and FEAT-144 steps unverified; support matrix is from the prototype server |
| merge_tier | 417 passed; only baseline red test_shared_otlp_export_and_cleanup |
| reuse | R6 for QSURL.md, env.example, CHANGES.rst; R7 for ODATA.md and test_docs.py |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 235s · Tokens: n/a |
