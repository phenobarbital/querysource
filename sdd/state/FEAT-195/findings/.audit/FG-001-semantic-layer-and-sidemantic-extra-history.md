---
id: FG-001
query_id: Q011
type: git_log
intent: "History and release tags of the semantic layer here"
executed_at: 2026-12-30T00:06:43Z
duration_ms: 0
parent_id: null
depth: 0
---

# FG-001 — The semantic layer and the sidemantic extra landed in one day (2026-10-15) and first shipped in 5.2.6

## Summary

All of `querysource/semantic` was authored on 2026-10-15 as FEAT-175 (TASK-897..905) by one author, plus three review-fix commits the same day. The `semantic` extra (`sidemantic[ossie]`) entered `pyproject.toml` in `b03e51db` (TASK-898, +6 lines). The first release tag containing it is **5.2.6 (2026-11-02)**; it is also in 5.3.0, 5.3.1, 5.3.2 and 5.4.0. The compiler adapter file has only three commits and no change since 2026-10-15; the only later commit under `querysource/semantic` is unrelated (`c61ab203`, RethinkDB removal, 2026-12-30).

## Citations

- commit: `b03e51db` — 2026-10-15 — feat(semantic-layer): TASK-898 — engine-committed coder deliverable
  path: `pyproject.toml` (1 file changed, 6 insertions) — introduces the `semantic` extra
  tags containing it (by date): 5.2.6 2026-11-02 · 5.3.0 2026-12-03 · 5.3.1 2026-12-24 · 5.3.2 2026-12-27 · 5.4.0 2026-12-27
- commit: `89de05b1` — 2026-10-15 — Jesus — feat(semantic-layer): TASK-903 — Sidemantic compiler (compile-only adapter)
  path: `querysource/semantic/compilers/sidemantic.py` (creation)
- commit: `d84e5af3` — 2026-10-15 — fix(semantic-layer): FEAT-175 code review fixes
  path: `querysource/semantic/compilers/sidemantic.py`
- commit: `87f6f34b` — 2026-10-15 — fix(semantic-layer): resolve all FEAT-175 review findings
  path: `querysource/semantic/compilers/sidemantic.py` (last change to the adapter)
- commits under `querysource/semantic` (all 2026-10-15): `889e48b4` TASK-897 · `949d5525` TASK-897 lint · `c31277c2` TASK-900 · `2fbbf8d1` TASK-902 · `8485ab9a` TASK-901 · `08b8cd7c` merge TASK-901 · `c4b1255d` TASK-905 · `211073d3` TASK-905 lint · `792a2819` TASK-900 review fixes
- commit: `c61ab203` — 2026-12-30 — feat!: discontinue the RethinkDB driver
  path: `querysource/semantic` (unrelated to the compiler)

## Notes

- The decision here (2026-10-15) predates ai-parrot's rev2 reversal (fetched 2026-10-25, see FG-002) by ten days, and the first release (2026-11-02) came after it: the extra shipped after ai-parrot had already dropped sidemantic.
- No commit touched the extra's version pin after `b03e51db`.
- [cross-lane: type=read, intent=confirm in CHANGES.rst which release notes announce the semantic extra, for the deprecation note]
