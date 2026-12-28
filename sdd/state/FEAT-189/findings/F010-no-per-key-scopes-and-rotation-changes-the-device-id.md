---
id: F010
query_id: Q010
type: read
intent: "Do API keys carry scopes?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F010 — no per key scopes and rotation changes the device id

## Summary

No. FEAT-144 of navigator-auth (approved, tasks pending) lists per-key scopes as a non-goal and gives a rotated key a new device_id, so device-pinned policies must be updated on every rotation. Policy scopes and has_scope exist, but for OAuth2 tokens.

## Citations

- path: `../navigator-auth/sdd/specs/entra-resource-bearer-apikey-rotation.spec.md`
  lines: 56
  symbol: `FEAT-144 non-goals`
  excerpt: |
    - Per-key scopes. A key acts as its owner; authorisation stays with the owner's policies.

- path: `../navigator-auth/sdd/specs/entra-resource-bearer-apikey-rotation.spec.md`
  lines: 137
  symbol: `FEAT-144 contract`
  excerpt: |
    | — | rotation endpoint; a rotated key has a new `device_id` |

- path: `.venv/lib/python3.11/site-packages/navigator_auth/abac/guardian.py`
  lines: 67-69
  symbol: `Guardian.has_scope`
  excerpt: |
        async def has_scope(self, request: web.Request, scopes: list) -> bool:
            """has_scope.
