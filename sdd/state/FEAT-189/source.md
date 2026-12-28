---
kind: inline
jira_key: null
fetched_at: 2026-12-28T16:53:45.698Z
summary_oneline: Allow API keys on stored MultiQuery, limited by per-key scopes and strict ABAC
---

Permitir API keys (X-API-KEY, navigator-auth APIKeyAuth) en MultiQuery guardadas (stored multi, /api/v3/queries/{slug} y /api/v1/service/queries/{slug} con provider multi), con control de permisos PBAC por cada consulta hija. Motivo: informes de Power BI que consumen slugs MultiQuery (p. ej. Roadshows_projected_exec) reciben 403 con API key y bloquean la migracion a API key; las consultas simples ya funcionan por /api/v1/service/queries/{slug}.

## User refinement during research (2026-12-28)

Aceptar API Keys debería tener restricciones, o sea, definir API keys con scopes y Politicas ABAC estrictas, un MultiQuery es un data pipeline peligroso si un API Key se filtra
