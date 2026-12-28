---
id: F037
query_id: "Q-DEPS"
type: grep
intent: "Follow-up: dependency pins relevant to OData (navigator-auth, navigator-api, lark, JWT/XML libs) in pyproject.toml."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 1
merged_from: [FC-037]
---

# F037 — pyproject.toml pins: navigator-auth[otel]>=1.0.0,<2; navigator-api>=2.12.22; lark>=1.3.1; lxml>=5.3.0; no direct JWT library

## Summary

Grep of `pyproject.toml` (`[project].dependencies` starts at L42): `lxml>=5.3.0` (L52), `navconfig[default,uvloop]>=2.2.0` (L72), `navigator-api[uvloop,locale]>=2.12.22` (L73), `pandas>=3.0,<4` (L108), `navigator-auth[otel]>=1.0.0,<2` (L116), `navigator-session>=1.2.0` (L117), `lark>=1.3.1` (L119), `pydantic>=2,<3` (L120); `pyarrow>=25` only in the optional `parquet` extra (L178). `requires-python = ">=3.11,<3.15"` (L22). No line matches `jwt|PyJWT|jose|msal|xmltodict|dicttoxml|orjson` as a direct dependency (a comment at L19 mentions `cryptography` arriving transitively): JWT/JWKS validation must come from navigator-auth's dependency set or be added explicitly. XML generation for CSDL can use `lxml` (already a hard dependency) or the stdlib.

## Citations

- path: `pyproject.toml`
  lines: 22,42,52,72,73,108,116,117,119,120,178
  symbol: `[project] dependencies`
  excerpt: |
    22:requires-python = ">=3.11,<3.15"
    42:dependencies = [
    52:    "lxml>=5.3.0",
    72:    "navconfig[default,uvloop]>=2.2.0",
    73:    "navigator-api[uvloop,locale]>=2.12.22",
    108:    "pandas>=3.0,<4",
    116:    "navigator-auth[otel]>=1.0.0,<2",
    117:    "navigator-session>=1.2.0",
    119:    "lark>=1.3.1",
    120:    "pydantic>=2,<3",

- path: `pyproject.toml`
  lines: 232
  symbol: `package-data for querysource.qsurl`
  excerpt: |
    232:"querysource.qsurl" = ["*.so", "*.pyd", "*.lark"]

- path: `pyproject.toml`
  lines: 340
  symbol: `commented local navigator-auth source override`
  excerpt: |
    340:# navigator-auth = { path = "../../navigator/navigator-auth", editable = true }

## Notes

- Package data rule `"querysource.qsurl" = ["*.so", "*.pyd", "*.lark"]` (L232): a new `odata` package shipping a `.lark` grammar needs an equivalent package-data entry or the grammar will be missing from wheels (cf. `tests/qsurl/test_wheel_layout.py`).
- RE2 regex evaluation in the residual stage depends on `pyarrow`, which is optional (fails closed without it, FC-007).
- `aiohttp` and `asyncdb` are not matched as direct dependency lines by this grep (they presumably arrive via navigator-api / extras) — not verified.
- Installed versions were not inspected (no `uv pip list` run) [cross-lane: type=codebase-navauth, intent=which JWT library and version navigator-auth 1.x depends on (PyJWT / jwcrypto / msal) and whether it exposes JWKS-based RS256 validation].

[citation-check: stale] pyproject.toml:22,42,52,72,73,108,116,117,119,120,178 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] pyproject.toml:232 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)

[citation-check: stale] pyproject.toml:340 — no excerpt line found verbatim in file (path exists; excerpt is a paraphrase or a hit-list, not a verbatim quote)
