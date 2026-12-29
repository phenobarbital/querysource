# TASK-1000: Pipeline capability classifier

**Feature**: FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC
**Spec**: `sdd/specs/apikeys-scoped-multiquery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. A keyed run of a stored MultiQuery needs one grant per risky capability the
pipeline uses (spec §2 table). Nothing in the codebase classifies a loaded pipeline by capability.
This task adds the pure function that does it, and refuses anything it cannot classify. The HTTP
handler (TASK-1003) calls it; this task wires nothing.

---

## Scope

**Ladder**: R7 · reuses `_output_step_names` (`querysource/queries/multi/__init__.py:119`), `_declares_hooks` (`:68`), `SOURCE_REGISTRY` (`querysource/queries/multi/sources/__init__.py:35`) · est. 60 LOC

- Add the constants `EXPORT_DESTINATIONS`, `KEYED_WRITE_DESTINATIONS`, `LOCAL_TRANSFORMS` and the
  function `pipeline_capabilities` to `querysource/queries/multi/__init__.py`, with the exact
  signature and docstring of the spec's Interface Skeleton.
- Write `tests/multi/test_pipeline_capabilities.py` with the six M1 tests of spec §4.

**NOT in scope**: calling the classifier from any handler (TASK-1003); changing
`WRITE_DESTINATIONS`, `pipeline_requires_write_grant` or `MultiQS`; any other file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/queries/multi/__init__.py` | MODIFY | three constants and `pipeline_capabilities` |
| `tests/multi/test_pipeline_capabilities.py` | CREATE | unit tests for the classifier |

---

## Codebase Contract (Anti-Hallucination)

> Test layout: QuerySource is a single package; tests live in `tests/` at the repo root. The
> `packages/<dist>/tests/` rule in `AGENTS.md` describes another repository and does not apply here.

> Verified against `7a770724` (dev, 2026-12-29).

### Verified Imports
```python
from collections.abc import Awaitable, Callable, Mapping   # verified: querysource/queries/multi/__init__.py:4 (add Sequence here)
from .sources import FileSource, ThreadQuery               # verified: querysource/queries/multi/__init__.py:34 (add SOURCE_REGISTRY here)
from querysource.queries.multi.sources import SOURCE_REGISTRY          # verified: querysource/queries/multi/sources/__init__.py:35
from querysource.outputs.destinations import DESTINATION_REGISTRY      # verified: querysource/outputs/destinations/__init__.py:198 (tests only)
```

### Existing Signatures to Use
```python
# querysource/queries/multi/__init__.py
def _declares_hooks(cfg: object) -> bool:                                      # line 68; True when a dict has a pre-hook/post-hook key
WRITE_DESTINATIONS: frozenset[str] = frozenset({"TableDelete", "ExecuteSQL"})  # line 116
def _output_step_names(output: object) -> set[str]:                            # line 119; returns set() for a non-list (it does NOT raise)
def pipeline_requires_write_grant(pipeline: object) -> bool:                   # line 164

# Runtime shapes the classifier must mirror (read-only reference):
#   options["Transform"] is a list of single-key dicts: [{"tOrder": {...}}, {"GoogleMaps": {...}}]   (:1008-1012)
#   options["Output"]    is a list of single-key dicts: [{"ToS3": {...}}]                              (:1082-1089)
#   sources              is the normalized list: [{"S3Source": {...}}, ...]
#   queries              maps alias -> entry dict; raw child = has "query" and no truthy "slug"; remote = truthy "remote"

# querysource/outputs/destinations/__init__.py — DESTINATION_REGISTRY keys:
#   "tableOutput", "TableOutput", "ToSharepoint", "ToS3", "Table", "TableDelete", "ExecuteSQL", "DWH"
# querysource/queries/multi/sources/__init__.py:35 — SOURCE_REGISTRY keys: AirtableSource, OneDriveSource,
#   SharepointSource, SmartSheetSource, S3Source, TableSource, ParquetFileSource, ParquetS3Source, ParquetGCSSource
# querysource/queries/multi/transformations/ — modules (*.py except __init__.py, abstract.py): correlation, crosstab,
#   DropCols, FilterCols, Forecast, Map, NormalizeColumns, pivot, PluckCols, tDiff, tExplode, tOrder, tPandas;
#   package google/ provides GoogleMaps
```

### Does NOT Exist
- ~~`querysource.queries.multi.pipeline_capabilities`~~, ~~`EXPORT_DESTINATIONS`~~, ~~`KEYED_WRITE_DESTINATIONS`~~,
  ~~`LOCAL_TRANSFORMS`~~ — this task adds them
- ~~a `DWHDestination` step name~~ — the registered step name is `"DWH"`
- ~~`slug:multi_*` members in navigator-auth `ActionType`~~ — the actions are plain strings; add no enum
- ~~a transform registry dict~~ — transforms are resolved by module name (`get_transform_module`); the test lists
  the directory instead
- ~~`_output_step_names` raising on malformed input~~ — it returns `set()`; the classifier must check the shape itself

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/queries/multi/__init__.py", "action": "MODIFY"},
    {"path": "tests/multi/test_pipeline_capabilities.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:querysource/queries/multi/__init__.py#_declares_hooks",
    "sym:querysource/queries/multi/__init__.py#_output_step_names",
    "sym:querysource/queries/multi/__init__.py#pipeline_requires_write_grant"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Pure and synchronous: no I/O, no logging of configuration, no mutation of the arguments.
- `ValueError` messages name the step, source type or transform only — never its configuration
  (configurations can hold credentials or SQL).
- Do not modify or reorder any existing line; only add.

### References in Codebase
- `querysource/queries/multi/__init__.py:164` — `pipeline_requires_write_grant`, the style to follow
- `tests/test_multiqs_write_gate.py` — style of the existing pipeline predicate tests

---

## Implementation Blueprint

### Steps (in order)
1. Extend the two import lines — *why*: `Sequence` and `SOURCE_REGISTRY` are the only names the new
   code needs that the module does not import yet.
2. Insert the constants and the function directly above `pipeline_requires_write_grant` — *why*:
   every helper they use (`_declares_hooks`, `WRITE_DESTINATIONS`, `_output_step_names`) is defined
   above that line, and the spec places the new code next to the existing write predicate.
3. Complete the `FILL IN` markers, then write the tests — *why*: the two registry tests are the
   guard that fails when someone adds a destination or transform without classifying it (AC 9).

### `querysource/queries/multi/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from collections.abc import Awaitable, Callable, Mapping' querysource/queries/multi/__init__.py)
# REPLACE line 4 with:
from collections.abc import Awaitable, Callable, Mapping, Sequence

# occurrences: 1 (verified: grep -c 'from .sources import FileSource, ThreadQuery' querysource/queries/multi/__init__.py)
# REPLACE line 34 with:
from .sources import SOURCE_REGISTRY, FileSource, ThreadQuery

# occurrences: 1 (verified: grep -c 'def pipeline_requires_write_grant(pipeline: object) -> bool:' querysource/queries/multi/__init__.py)
# BEFORE — insert above `def pipeline_requires_write_grant(pipeline: object) -> bool:` (verified: querysource/queries/multi/__init__.py:164)
#: Output steps that send data outside the databases (need ``slug:multi_export``).
EXPORT_DESTINATIONS: frozenset[str] = frozenset({"ToS3", "ToSharepoint"})

#: Output steps that write to a database or DWH (need ``slug:multi_write``).
KEYED_WRITE_DESTINATIONS: frozenset[str] = WRITE_DESTINATIONS | frozenset(
    {"Table", "TableOutput", "tableOutput", "DWH"}
)

#: Transform steps that run in-process on the DataFrame (no capability needed).
LOCAL_TRANSFORMS: frozenset[str] = frozenset({
    "correlation", "crosstab", "DropCols", "FilterCols", "Forecast", "Map", "NormalizeColumns",
    "pivot", "PluckCols", "tDiff", "tExplode", "tOrder", "tPandas",
})


def pipeline_capabilities(queries: Mapping[str, Any], files: Mapping[str, Any],
                          sources: Sequence[Mapping[str, Any]], options: Mapping[str, Any]) -> frozenset[str]:
    """<copy the docstring from spec §3 Module 1 verbatim: summary, Args, Returns, Raises>"""
    needed = {"slug:multi_execute"}
    if files or sources:
        needed.add("slug:multi_source")
    # FILL IN: source types — every key of every entry in ``sources`` must be in SOURCE_REGISTRY;
    #          a non-mapping entry or an unknown key raises ValueError naming the key only (AC 5)
    # FILL IN: children — for each entry in ``queries.values()``: "query" present and no truthy "slug"
    #          adds slug:multi_raw; truthy "remote" adds slug:multi_remote; _declares_hooks(entry)
    #          adds slug:multi_write (spec §2 table)
    # FILL IN: Output — when ``options`` has "Output": it must be a list/tuple of dicts, else ValueError;
    #          each step name in EXPORT_DESTINATIONS adds slug:multi_export, in KEYED_WRITE_DESTINATIONS
    #          adds slug:multi_write, anything else raises ValueError naming the step (AC 5)
    # FILL IN: Transform — when ``options`` has "Transform": it must be a list/tuple of dicts, else
    #          ValueError; "GoogleMaps" adds slug:multi_export, a name in LOCAL_TRANSFORMS adds nothing,
    #          anything else raises ValueError naming the transform (AC 5)
    return frozenset(needed)
```
**Why this shape**: the signature, the three constants and the set of action names are fixed by the
spec's Interface Skeleton and §2 table and must not change. The function refuses instead of
guessing because an unclassified step could write or export without a grant. `_output_step_names`
silently ignores malformed input, so the shape check is explicit here.

### `tests/multi/test_pipeline_capabilities.py` (CREATE)
```python
"""Capability classification of loaded MultiQuery pipelines (FEAT-189, TASK-1000)."""
from pathlib import Path

import pytest

import querysource.queries.multi.transformations as transformations
from querysource.outputs.destinations import DESTINATION_REGISTRY
from querysource.queries.multi import (
    EXPORT_DESTINATIONS,
    KEYED_WRITE_DESTINATIONS,
    LOCAL_TRANSFORMS,
    pipeline_capabilities,
)

_CHILD = {"a": {"slug": "child"}}


def test_read_only_pipeline_needs_only_execute() -> None:
    """Slug children and local transforms need only the base action."""
    options = {"Transform": [{"tOrder": {}}]}
    assert pipeline_capabilities(_CHILD, {}, [], options) == {"slug:multi_execute"}


# FILL IN: test_capability_per_feature — pytest.mark.parametrize over (queries, files, sources, options,
#          expected action): files, sources, raw child, remote child, a child with "pre-hook", every name in
#          EXPORT_DESTINATIONS | KEYED_WRITE_DESTINATIONS as an Output step, and GoogleMaps (spec §2 table)
# FILL IN: test_unknown_output_source_or_transform_is_refused — each unknown name raises ValueError and a
#          marker string placed in its configuration does NOT appear in str(error) (AC 5)
# FILL IN: test_malformed_output_or_transform_is_refused — a dict or a string as Output / Transform raises
#          ValueError


def test_every_registered_destination_is_classified() -> None:
    """A new destination must be classified before it can be used with a key."""
    assert set(DESTINATION_REGISTRY) <= EXPORT_DESTINATIONS | KEYED_WRITE_DESTINATIONS


def test_every_transform_module_is_classified() -> None:
    """A new transform module must be classified before it can be used with a key."""
    folder = Path(transformations.__file__).parent
    modules = {p.stem for p in folder.glob("*.py")} - {"__init__", "abstract"}
    assert modules <= LOCAL_TRANSFORMS
    assert (folder / "google").is_dir()
```
**Why**: the two registry tests read the real registries, so they fail the day a destination or
transform is added without a decision. They must not be rewritten to use hard-coded lists.

### FILL IN checklist
- [ ] `__init__.py::pipeline_capabilities` docstring — copied verbatim from spec §3 Module 1
- [ ] `__init__.py::pipeline_capabilities` source types — bounded by AC 5
- [ ] `__init__.py::pipeline_capabilities` children — bounded by spec §2 table
- [ ] `__init__.py::pipeline_capabilities` Output — bounded by AC 5
- [ ] `__init__.py::pipeline_capabilities` Transform — bounded by AC 5
- [ ] `test_pipeline_capabilities.py` three remaining tests — bounded by spec §4 Unit Tests (M1 rows)

---

## Acceptance Criteria

- [ ] `pipeline_capabilities` and the three constants exist with the spec's signature and values
- [ ] The six M1 tests of spec §4 exist and pass
- [ ] Unknown or malformed Output / source / Transform raises `ValueError` without echoing configuration
- [ ] `ruff check querysource/queries/multi/__init__.py tests/multi/test_pipeline_capabilities.py` passes
- [ ] No existing line of `querysource/queries/multi/__init__.py` is changed other than the two imports

---

## Validation Commands

- `pytest tests/multi/test_pipeline_capabilities.py -q`

---

## Test Specification

See the CREATE block above; the scaffold is the test file's starting point.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug apikeys-scoped-multiquery --feature-id FEAT-189`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/apikeys-scoped-multiquery.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - Earlier tasks of this feature move line numbers: locate every edit by its anchor text
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/apikeys-scoped-multiquery.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `FILL IN` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-1000 apikeys-scoped-multiquery verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

Implemented by the orchestrator after two empty coder deliveries (gpt-6.1-terra, gpt-6.2-sol; no eligible retry seat).
Merge-tier gate passed (86 passed, 1 baseline red). Commits 1bbc0f76 and lint fabca299.
Reuse: no classifier existed (R7); reuses _declares_hooks, SOURCE_REGISTRY, WRITE_DESTINATIONS.
Deviations: placed after pipeline_requires_write_grant per the spec (the blueprint said above); a child that is not a dict is also refused; docstring drops the line-number notes.

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
