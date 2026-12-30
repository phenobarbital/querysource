---
kind: inline
jira_key: null
fetched_at: 2026-12-30T00:05:23Z
summary_oneline: Replace AGPL sidemantic in the semantic layer with an own sqlglot compiler and drop the extra
---

Reemplazar sidemantic (AGPL-3.0) en el semantic layer de QuerySource (FEAT-175) por un compilador sqlglot propio detrás del SemanticCompiler Protocol existente, y eliminar el extra `semantic = ["sidemantic[ossie]..."]` de pyproject.toml. Motivo: licencia AGPL-3.0 incompatible con ai-parrot; ai-parrot ya descartó sidemantic el 2026-10-21 (FEAT-704 rev2, regla clean-room, compilador sqlglot propio como único motor, SemaFlow MIT para la fase Rust; ver sdd/proposals/semantic-layer-rev2.proposal.md en ../ai-parrot). OBLIGATORIO: leer el estado actual del repo hermano ../ai-parrot (rev2 proposal, FEAT-704/FEAT-738, compilador sqlglot nativo, loader Ossie, governance/RLS) para alinear el diseño y evaluar reutilización en lugar de reimplementar. Alcance en QuerySource: querysource/semantic/compilers/sidemantic.py, compilers/__init__.py (get_compiler), loader de modelos Ossie/YAML nativo, validación de esquema Ossie (jsonschema), SecurityPolicy/row_filters, tests/semantic, docs/SEMANTIC_LAYER.md, uv.lock. sidemantic ya está publicado como extra en 5.2.6–5.4.0, así que hay que considerar la ruta de migración/deprecación.

## User instruction (2026-12-30)

"si, abre un sdd-proposal y recuerda leer el current status del repo de ai-parrot (../ai-parrot)"
