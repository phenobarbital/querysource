---
type: feature
base_branch: dev
projects: [querysource]
tags: [odata, powerbi, oauth2-gateway]
docs:
  policy: none
---

# Feature Specification: Power BI gateway OAuth connector

**Feature ID**: FEAT-198
**Status**: deferred
**Discovered-from**: `issue:4bdf93ac4ddf`

## Scope

TASK-979 owns the connector, packaging instructions and end-to-end validation described in
[Module 12 of FEAT-188](querysource-powerbi.spec.md#module-12-gateway-connector). The server
routes delivered by TASK-992 and the NA-5 bearer identity contract are external requirements
for live validation. Keep server implementation and its tests in FEAT-188.

## Acceptance criteria

- Build the Power Query package reproducibly using a public OAuth client and PKCE. Document
  callback registration, gateway installation, consent, refresh and revocation.
- Check scoped rows and pagination with PQTest, including TestConnection and renewal after expiry.
- Complete Spike 4 and the connector portions of AC13–AC15 from FEAT-188. Record separate
  redacted evidence of scheduled Service refresh and refusal after grant revocation.

### Validation Contract

tests:
- tests/e2e/test_powerbi_gateway_oauth.py
markers: none

### Live validation

Run offline fixture and result checks by default. With `QS_POWERBI_E2E=1`, fail on missing
prerequisites. A skipped live test leaves gateway support unverified. Follow TASK-979 for
the isolated tenant, consent, evidence and cleanup requirements.
