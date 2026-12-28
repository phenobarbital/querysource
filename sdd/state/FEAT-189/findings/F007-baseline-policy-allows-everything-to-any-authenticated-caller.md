---
id: F007
query_id: Q007
type: read
intent: "What would a leaked key be able to reach with the shipped policies?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F007 — baseline policy allows everything to any authenticated caller

## Summary

baseline.yaml allows every resource and action to any authenticated subject at priority 1, and admin_full_access allows everything to superuser and admin at priority 100. No shipped policy mentions auth_methods or api_keys, so a key has exactly the reach of its owner.

## Citations

- path: `policies/baseline.yaml`
  lines: 21-42
  symbol: `authenticated_allow_all`
  excerpt: |
      - name: authenticated_allow_all
        effect: allow
        description: >
          Soft baseline: any authenticated user may use all QuerySource resources.
          Lowest priority and non-enforcing so specific deny/allow policies override
          it without removing this file. Anonymous requests are still denied (404).
          Sessionless-authorized clients (group "authorized", stamped by a
          navigator-auth authz_* backend) are excluded: they are authorized, not

- path: `policies/defaults.yaml`
  lines: 7-42
  symbol: `admin_full_access`
  excerpt: |
      - name: admin_full_access
        effect: allow
        description: >
          Superuser and admin groups have unrestricted access to all
          QuerySource resources. Without this policy, no user can execute
          any slug, raw query, datasource, or driver.
        resources:
          - "slug:*"

## Notes

Already true today for single slugs on /api/v1/service/queries/{slug}. The production policy set was not inspected.
