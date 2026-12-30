---
id: FC-006
query_id: Q006
type: read
intent: "What do the docs and the FEAT-175 spec promise publicly?"
executed_at: 2026-12-30T00:09:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-006 — Public promises: two model formats, sidemantic-native metric keys, `security:` blocks, seven dialects, a licence note

## Summary

`docs/SEMANTIC_LAYER.md` documents the model as "Sidemantic's native YAML or Ossie", states that metric keys are sidemantic's (`agg`, `sql`; `type`/`expression` rejected), lists `compiler: sidemantic` as the only compiler, presents sidemantic `security:` (Jinja boolean `access`) as governance layer 3 of 4, maps drivers to seven dialects (`postgres`, `bigquery`, `mysql`, `tsql`, `oracle`, `sqlite`, `ansi`), and carries the AGPL licence note. The FEAT-175 spec explicitly listed "an in-house Ossie compiler" as a Non-Goal (brainstorm Option B rejected for effort) and recorded AGPL as approved "as an unmodified optional dependency" — both decisions are what this proposal reverses. Spec AC-3/AC-4/AC-8 are written in sidemantic terms (no duckdb import, `CompileOnlyAdapter`, `load_from_file`).

## Citations

- path: `docs/SEMANTIC_LAYER.md`
  lines: 3-16
  symbol: intro / install
  excerpt: |
    dialect with [Sidemantic](https://github.com/sidequery/sidemantic) ... Models are written in
    Sidemantic's native YAML or in Ossie format.
    uv pip install "querysource[semantic]"   # sidemantic[ossie]>=0.12,<0.13 and sqlglot
    Without the extra ... compiling a semantic slug returns **501**

- path: `docs/SEMANTIC_LAYER.md`
  lines: 27-50
  symbol: Resource YAML
  excerpt: |
    format: sidemantic         # "sidemantic" or "ossie" (default: ossie)
    compiler: sidemantic       # only supported compiler
    - Metric keys are Sidemantic's native ones (`agg`, `sql`); `type`/`expression` are rejected.

- path: `docs/SEMANTIC_LAYER.md`
  lines: 93-98
  symbol: Governance
  excerpt: |
    3. **Sidemantic `security:`** blocks in the model. The compiler receives `user_attributes` equal to
       `QSPrincipal.to_userinfo()` plus `tenant_id`. A model with a `security:` block and no principal is
       **403**. Note that `access` is a Jinja boolean expression or a bool.

- path: `docs/SEMANTIC_LAYER.md`
  lines: 112-124
  symbol: Dialects
  excerpt: |
    | `pg`, `pg_admin` | `postgres` | `bigquery` | `bigquery` | `mysql`, `mariadb` | `mysql` |
    | `sqlserver` | `tsql` | `oracle` | `oracle` | `sqlite` | `sqlite` | any other SQL driver | `ansi` |

- path: `docs/SEMANTIC_LAYER.md`
  lines: 189-193
  symbol: License note
  excerpt: |
    Sidemantic is AGPL-3.0. QuerySource uses it unmodified, as an **optional** extra
    (`querysource[semantic]`), and imports it lazily only from `querysource/semantic/compilers/sidemantic.py`.

- path: `sdd/specs/semantic-layer.spec.md`
  lines: 72-74
  symbol: Non-Goals
  excerpt: |
    - Executing through Sidemantic or DuckDB (compile-only by decision).
    - An in-house Ossie compiler (brainstorm Option B, rejected: High effort for a

- path: `sdd/specs/semantic-layer.spec.md`
  lines: 1082-1082
  symbol: Open Questions (AGPL)
  excerpt: |
    - [x] AGPL-3.0 optional extra and DuckDB on workers — *Resolved in brainstorm*: Approved as an unmodified optional dependency (`querysource[semantic]`) ...

## Notes

- The MultiQS section (docs line 187) says remote executors do not propagate the principal and "only `security:` models fail closed there" — behaviour tied to sidemantic `security:`.
- Whatever sidemantic-native YAML accepts beyond the documented keys (joins/relationships, `security.row_filters`, derived metrics, segments, Jinja) is implicitly reachable by stored slugs today, because the document is passed to sidemantic unvalidated; the usage in real deployments is unknown from the repo.
