# TASK-1003: Key decision with per-action policy evidence (`_authorize_key`)

**Feature**: FEAT-189 — Scoped API keys for stored MultiQuery pipelines under strict ABAC
**Spec**: `sdd/specs/apikeys-scoped-multiquery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-1000, TASK-1001, TASK-1002
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, the decision half (spec §2 step 4a–4c). This task adds
`QueryHandler._authorize_key`: given a verified keyed request and the loaded pipeline, it decides
whether this key may run it. It is not called by anything yet. TASK-1004 wires it into
`_authorize_pipeline` and removes the tenant gate in one commit, so the route stays closed to keys
until both the decision and its wiring exist.

A denied Boolean is not enough evidence here. QuerySource's `evaluate` turns evaluator exceptions
into "denied", and navigator-auth returns an error-shaped denial when its engine fails. The method
therefore checks which policy decided, for the real key and for a synthetic device of the same owner.

---

## Scope

**Ladder**: R7 · reuses `resolve_evaluator`, `build_eval_context`, `evaluate` (`querysource/auth/enforcement.py:70,103,122`) and `pipeline_capabilities` (TASK-1000) · est. 120 LOC shared with TASK-1004

- Add `QueryHandler._authorize_key(self, request, queries, files, sources, options) -> None` to
  `querysource/handlers/multi.py`, with the checks listed in the blueprint.
- Add a module-private constant for the reserved nil device and the default-deny policy name.
- Add unit tests that call `_authorize_key` directly, to `tests/auth/test_apikey_multiquery.py`.

**NOT in scope**: calling `_authorize_key` from `_authorize_pipeline`, the keyed body path in
`query()`, the tenant gate (all TASK-1004); the existing resource preflights; audit fields (TASK-1005).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `querysource/handlers/multi.py` | MODIFY | `_authorize_key` and two private constants |
| `tests/auth/test_apikey_multiquery.py` | MODIFY | unit tests of the key decision |

---

## Codebase Contract (Anti-Hallucination)

> Test layout: QuerySource is a single package; tests live in `tests/` at the repo root. The
> `packages/<dist>/tests/` rule in `AGENTS.md` describes another repository and does not apply here.

> Verified against `7a770724` (dev, 2026-12-29). **[1.1.0 wheel]** = read from
> `navigator_auth-1.1.0-cp312-cp312-manylinux_2_28_x86_64.whl`. Line numbers in
> `querysource/handlers/multi.py` are from before TASK-1002; locate edits by anchor text.

### Verified Imports
```python
from aiohttp import web                                            # verified: querysource/handlers/multi.py:7
from navigator_auth.conf import (                                  # [1.1.0 wheel] navigator_auth/conf.py:116,119,127; AUTH_SESSION_OBJECT verified: querysource/handlers/tenant.py:12
    AUTH_API_KEY_IDENTITY_KEY, AUTH_MECHANISM_APIKEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT,
)
from ..auth import ResourceType                                    # verified: querysource/handlers/multi.py:10
from ..auth.enforcement import build_eval_context, evaluate, resolve_evaluator   # verified: querysource/auth/enforcement.py:70,103,122
from ..queries.multi import WRITE_DESTINATIONS, _declares_hooks, _output_step_names   # verified: querysource/handlers/multi.py:24 (extend with pipeline_capabilities, added by TASK-1000)
```

### Existing Signatures to Use
```python
# querysource/auth/enforcement.py
class AccessDecision:                    # line 39
    allowed: bool; pbac_enabled: bool; matched_policy: str | None = None; reason: str | None = None
def resolve_evaluator(request, *, detached: bool) -> tuple[bool, Any]:       # line 70; detached=True -> shallow copy, fresh _cache
def build_eval_context(*, userinfo: dict, user: Any, session: Any, request=None) -> Any:   # line 103
async def evaluate(evaluator, ctx, resource_type, resource_name: str, action: str) -> AccessDecision:  # line 122
#   an evaluator exception returns AccessDecision(allowed=False, matched_policy=None, reason="evaluator error")

# querysource/auth/request_gate.py:183 — how the normal gate builds a context (same arguments here):
#   ctx = build_eval_context(userinfo=userinfo, user=user, session=session, request=request)
#   with userinfo = session[AUTH_SESSION_OBJECT], user = userinfo

# querysource/handlers/tenant.py:286-304 — what a keyed request carries when it reaches the handler:
#   request[AUTH_MECHANISM_KEY] == AUTH_MECHANISM_APIKEY; request["authenticated"] is True
#   request["user_session"] = {"user_id", "username", "userinfo": claims, AUTH_SESSION_OBJECT: claims}
# querysource/handlers/tenant.py:207,213 — request["qs_definition"] = LoadedDefinition; its .identity.slug is the
#   canonical parent slug the dispatcher selected (match_info slug with any ":format" suffix removed)

# querysource/queries/multi/__init__.py (TASK-1000)
def pipeline_capabilities(queries, files, sources, options) -> frozenset[str]:   # raises ValueError for unknown/malformed

# navigator-auth [1.1.0 wheel]
# backends/api.py:261      request[AUTH_API_KEY_IDENTITY_KEY] = (int(row["user_id"]), str(row["device_id"]).lower())
# abac/context.py:354      EvalContext stores store["auth_mechanism"], store["api_key_identity"]; spec §8 Q3 verified
#                          that assigning ctx.api_key_identity = (owner, device) is honoured by the evaluator
# abac/policies/evaluator.py:376  evaluator._index is a PolicyIndex
#   PolicyIndex.get_all_by_name(name) -> list[ResourcePolicy]   (171)   — use this, never get_by_name
#   PolicyIndex.all() -> list[ResourcePolicy]                   (182)
#   :475 a reload REPLACES evaluator._index; it does not mutate the old index
#   :736 result.matched_policy is the winning policy's name; :748 an engine error gives matched_policy=None
# abac/policies/abstract.py:86,112,121,130  policy.name, policy.effect (PolicyEffect), policy.priority, policy.enforcing
#   PolicyEffect.ALLOW / PolicyEffect.DENY (abstract.py:11); bool(PolicyEffect.DENY) is False
# abac/policies/resource_policy.py:48-69
#   policy._resource_patterns: list[ResourcePattern]  (ResourcePattern.resource_type, .pattern — resources.py:88-89)
#   policy._subjects: SubjectSpec;  policy._actions: set[str]  (empty set = matches every action)
# abac/policies/resources.py:183-191
#   SubjectSpec.auth_methods: Optional[set[str]];  SubjectSpec.api_keys: Optional[set[tuple[int, Optional[str]]]]
#   an api_keys entry (owner, None) is an owner-wide selector; device ids are normalized lower-case UUID strings
```

### Does NOT Exist
- ~~`QueryHandler._authorize_key`~~ and any read of ~~`AUTH_API_KEY_IDENTITY_KEY`~~ in `querysource/` — this task adds them
- ~~a public policy-lookup API on the evaluator~~ — only the private `_index`; keep its use inside `_authorize_key`
- ~~`AccessDecision.policy`~~, ~~`AccessDecision.effect`~~ — only `allowed`, `pbac_enabled`, `matched_policy`, `reason`
- ~~`PolicyIndex.get(name)`~~ — the methods are `get_by_name`, `get_all_by_name`, `all`
- ~~`self._enforce_pbac` returning a decision~~ — it returns `None` and raises 404; it cannot supply evidence
- ~~per-key scopes on the key (`Guardian.has_scope`)~~ — OAuth2 only; Phase 2
- ~~a public `NIL_DEVICE` symbol~~ — the constant is module-private (`_NIL_DEVICE`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "querysource/handlers/multi.py", "action": "MODIFY"},
    {"path": "tests/auth/test_apikey_multiquery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:querysource/handlers/multi.py#QueryHandler._authorize_pipeline",
    "sym:querysource/auth/enforcement.py#resolve_evaluator",
    "sym:querysource/auth/enforcement.py#build_eval_context",
    "sym:querysource/auth/enforcement.py#evaluate",
    "sym:querysource/auth/enforcement.py#AccessDecision"
  ]
}
```

---

## Implementation Notes

### Status mapping (fixed by spec §2)
| Situation | Raise |
|---|---|
| missing or inconsistent key evidence; classifier `ValueError`; raw or remote child | `web.HTTPForbidden` |
| no evaluator; default deny missing; nil device named by any loaded selector | `web.HTTPForbidden` |
| synthetic decision allowed, or denied without a named enforcing deny | `web.HTTPForbidden` |
| real decision denied by a named policy | `web.HTTPNotFound` |
| real decision denied with `matched_policy is None` (error or default) | `web.HTTPForbidden` |
| real decision allowed but the winning policy is not an exact grant, or its name is ambiguous | `web.HTTPForbidden` |

### Key Constraints
- Responses and logs never name a policy, a step configuration, the key or the device. Log the
  reason category only, through `self.logger`.
- One detached evaluator for the whole method; both contexts are built from the same real request,
  so tenant scope and environment are identical.
- If navigator-auth cannot supply the evidence (missing `_index`, missing attribute), refuse with
  403. Never fall back to the Boolean.
- Navigator-auth 1.1.0 must be installed; if `from navigator_auth.conf import AUTH_API_KEY_IDENTITY_KEY`
  fails, stop and report (host operator action, spec §7).

### References in Codebase
- `querysource/auth/request_gate.py:163-187` — evaluator and context usage in the normal gate
- `tests/auth/test_apikey_multiquery.py` — `_evaluator` and `_key_context` helpers from TASK-1001

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports and add the two private constants — *why*: the method needs the key evidence
   constants and the classifier, and the reserved values must be defined once.
2. Add `_authorize_key` directly above `_authorize_pipeline` — *why*: it is the first half of the
   same decision; do not call it from anywhere in this task.
3. Complete the `FILL IN` markers in the order written — *why*: the order is the spec's order
   (evidence, classify, snapshot checks, per-action decisions) and decides which status wins.
4. Add the unit tests, one per row of the status mapping.

### `querysource/handlers/multi.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from ..queries.multi import WRITE_DESTINATIONS, _declares_hooks, _output_step_names' querysource/handlers/multi.py)
# REPLACE that line (verified: querysource/handlers/multi.py:24) with:
from ..queries.multi import (
    WRITE_DESTINATIONS,
    _declares_hooks,
    _output_step_names,
    pipeline_capabilities,
)
# and add next to the other third-party imports (after `from aiohttp import web`, line 7):
from navigator_auth.conf import (
    AUTH_API_KEY_IDENTITY_KEY,
    AUTH_MECHANISM_APIKEY,
    AUTH_MECHANISM_KEY,
    AUTH_SESSION_OBJECT,
)
# and extend the local auth imports (below `from ..auth import ResourceType`, line 10):
from ..auth.enforcement import build_eval_context, evaluate, resolve_evaluator

# Module level, below `_has_raw_child` (ends at line 43):
#: Reserved device for the synthetic check; no real key may use it.
_NIL_DEVICE = "00000000-0000-0000-0000-000000000000"
#: The shipped enforcing deny that must be loaded (policies/apikeys.yaml).
_KEY_DEFAULT_DENY = "apikey_multiquery_default_deny"
#: Reserved in Phase 1: refused even with a grant.
_RESERVED_CAPABILITIES = frozenset({"slug:multi_raw", "slug:multi_remote"})

# occurrences: 1 (verified: grep -c 'async def _authorize_pipeline(' querysource/handlers/multi.py)
# BEFORE — insert above `    async def _authorize_pipeline(` (verified: querysource/handlers/multi.py:223)
    async def _authorize_key(
        self, request: web.Request, queries: dict, files: dict, sources: list, options: dict,
    ) -> None:
        """Check the verified device and the active policies for every required capability.

        Args:
            request: The verified API-key request.
            queries: The ``queries`` mapping of the loaded pipeline.
            files: The ``files`` mapping of the loaded pipeline.
            sources: The normalized ``sources`` list of the loaded pipeline.
            options: The remaining pipeline options, ``Output`` and ``Transform`` included.

        Raises:
            web.HTTPForbidden: For missing or inconsistent key evidence, an unsupported pipeline
                component, or policy evidence that is missing, ambiguous or errored.
            web.HTTPNotFound: When a named policy denies the key a required capability.
        """
        session = request.get("user_session")
        claims = session.get(AUTH_SESSION_OBJECT) if isinstance(session, dict) else None
        identity = request.get(AUTH_API_KEY_IDENTITY_KEY)
        # FILL IN: evidence — identity must be a 2-tuple (int owner, str device), device != _NIL_DEVICE,
        #          claims a dict whose int(user_id) == owner; otherwise HTTPForbidden (spec §2 step 4a)
        try:
            needed = pipeline_capabilities(queries, files, sources, options)
        except ValueError as err:
            self.logger.warning("Keyed MultiQuery refused: unsupported pipeline component")
            raise web.HTTPForbidden() from err
        if needed & _RESERVED_CAPABILITIES:
            raise web.HTTPForbidden()
        definition = request.get("qs_definition")
        parent = getattr(getattr(definition, "identity", None), "slug", None)
        _, evaluator = resolve_evaluator(request, detached=True)
        index = getattr(evaluator, "_index", None)
        # FILL IN: snapshot guards — HTTPForbidden when parent is empty, evaluator or index is None,
        #          index.get_all_by_name(_KEY_DEFAULT_DENY) is not exactly one enforcing DENY policy, or any
        #          policy in index.all() has an api_keys selector whose device is _NIL_DEVICE (spec §2, AC 8)
        real = build_eval_context(userinfo=claims, user=claims, session=session, request=request)
        synthetic = build_eval_context(userinfo=claims, user=claims, session=session, request=request)
        synthetic.api_key_identity = (identity[0], _NIL_DEVICE)
        for action in sorted(needed):
            probe = await evaluate(evaluator, synthetic, ResourceType.SLUG, parent, action)
            # FILL IN: synthetic evidence — HTTPForbidden unless probe.allowed is False and
            #          probe.matched_policy resolves (get_all_by_name) to exactly one policy that is an
            #          enforcing DENY with priority >= the default deny's (spec §3 Module 3, AC 8)
            decision = await evaluate(evaluator, real, ResourceType.SLUG, parent, action)
            # FILL IN: real evidence — matched_policy None -> HTTPForbidden; denied by a named policy ->
            #          HTTPNotFound; allowed -> the name must resolve to exactly one enforcing ALLOW with
            #          priority above the default deny whose _subjects.auth_methods contains "apikey", whose
            #          _subjects.api_keys contains (owner, device) and no (owner, None) entry, whose
            #          _resource_patterns contain the exact slug pattern for parent and whose _actions
            #          contain this action explicitly; anything else -> HTTPForbidden (spec §3 Module 3, AC 4)
        request["qs_capabilities"] = needed
```
**Why this shape**: the signature is the spec's Interface Skeleton. The method evaluates through
`evaluate` (which already normalizes exceptions) and then inspects the named policy, because the
Boolean alone cannot tell a grant from a broad allow or a denial from an engine error.
`request["qs_capabilities"]` is set last so the audit (TASK-1005) records only fully checked runs.
The synthetic context is a second context from the same request with only the device replaced, so
both decisions share tenant scope and environment.

### `tests/auth/test_apikey_multiquery.py` (MODIFY)
```python
# Append at the end of the file (created by TASK-1001; reuse its _evaluator, _key_context, _DEVICE):
# FILL IN: a `_grant(action, slug="report", **overrides)` helper returning YAML for one device-pinned,
#          enforcing, priority-600 allow, and a `_handler_request(tmp_path, monkeypatch, *yaml_docs)` helper
#          returning (QueryHandler instance, request) with the evidence of spec §4 "Test Data / Fixtures"
# FILL IN: test_missing_key_evidence_is_403 — keyed mechanism without the identity pair; also owner mismatch
# FILL IN: test_unknown_step_is_403 — options {"Output": [{"Mystery": {}}]}
# FILL IN: test_reserved_capability_is_403_even_when_granted — raw child and remote child, each with a grant
# FILL IN: test_probe_refuses_unpinned_policies — only an allow-all policy loaded (no default deny)
# FILL IN: test_policy_evidence_failure_is_403 — parametrized: evaluator.check_access raising, decision with
#          matched_policy None, two policies sharing the winning name, a selector naming the nil device
# FILL IN: test_owner_wide_grant_is_refused — api_keys entry with user_id and no device_id
# FILL IN: test_effective_allow_requires_exact_grant — wildcard slug, wildcard/empty actions, non-enforcing,
#          priority <= 500; each 403 or 404 per the status mapping
# FILL IN: test_capability_denied_is_404 — grant for multi_execute only, pipeline with an Output write step
# FILL IN: test_exact_grants_set_capabilities — matching grants for every needed action: no exception and
#          request["qs_capabilities"] == the classifier's result
```
**Why**: one test per row of the status mapping; each asserts the exception type, since the HTTP
status is the security property. End-to-end coverage through the route belongs to TASK-1004.

### FILL IN checklist
- [ ] `_authorize_key` evidence check — bounded by spec §2 step 4a
- [ ] `_authorize_key` snapshot guards — bounded by spec §2 (default deny present, nil device reserved), AC 8
- [ ] `_authorize_key` synthetic evidence — bounded by spec §3 Module 3, AC 8
- [ ] `_authorize_key` real evidence — bounded by spec §3 Module 3, AC 4
- [ ] `test_apikey_multiquery.py` two helpers and nine tests — bounded by spec §4 (M3 unit rows) and the status mapping above

---

## Acceptance Criteria

- [ ] `QueryHandler._authorize_key` exists with the spec's signature and is called by nothing
- [ ] Every row of the status mapping has a passing test
- [ ] `request["qs_capabilities"]` is set only after every capability passed
- [ ] No response or log line contains a policy name, a device id or the key
- [ ] The TASK-1001 tests in the same file still pass
- [ ] `ruff check querysource/handlers/multi.py tests/auth/test_apikey_multiquery.py` passes

---

## Validation Commands

- `pytest tests/auth/test_apikey_multiquery.py -q`
- `pytest tests/handlers/test_multiquery_stored_preflight.py -q`

---

## Test Specification

See the test block above. Policies are written to `tmp_path` and loaded by the real evaluator; no
database, network or worker is used.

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
9. **Close the task** with `parrot sdd task close TASK-1003 apikeys-scoped-multiquery verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-1003
- Feature: apikeys-scoped-multiquery
- Implementation SHA: 612977639821e31a4c52b78983b6c82db5894fc2
- Closed at (UTC): 2026-12-29T02:38:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet, then gpt-6.2-sol · Backend: native, codex · Model: sonnet, gpt-6.2-sol · Attempts: 2 · Duration: 65s (attempt 2; attempt 1 n/a) · Tokens: n/a |
