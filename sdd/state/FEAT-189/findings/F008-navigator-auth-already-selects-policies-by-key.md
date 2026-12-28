---
id: F008
query_id: Q008
type: read
intent: "Can ABAC target one API key?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F008 — navigator auth already selects policies by key

## Summary

Yes, in the installed navigator-auth 1.1.0. SubjectSpec accepts auth_methods and api_keys selectors, the latter as owner user_id plus optional device_id. The key identity comes from verified request evidence only. Resolution is by priority, with deny winning ties.

## Citations

- path: `.venv/lib/python3.11/site-packages/navigator_auth/abac/policies/resources.py`
  lines: 183-192
  symbol: `SubjectSpec`
  excerpt: |
    class SubjectSpec:
        """Specification for policy subjects (who the policy applies to)."""
        groups: Set[str] = field(default_factory=set)
        users: Set[str] = field(default_factory=set)
        roles: Set[str] = field(default_factory=set)
        exclude_groups: Set[str] = field(default_factory=set)
        exclude_users: Set[str] = field(default_factory=set)
        auth_methods: Optional[Set[str]] = None

- path: `.venv/lib/python3.11/site-packages/navigator_auth/abac/context.py`
  lines: 217-230
  symbol: `snapshot_request_credentials`
  excerpt: |
    def snapshot_request_credentials(
        request: Any, user: Any, userinfo: Any
    ) -> tuple[Optional[str], Optional[tuple[int, str]]]:
        """Read verified request evidence and check every available owner.

        Args:
            request: The current request.
            user: The request's user object, if any.

- path: `.venv/lib/python3.11/site-packages/navigator_auth/backends/api.py`
  lines: 261
  symbol: `APIKeyAuth.authorize`
  excerpt: |
            request[AUTH_API_KEY_IDENTITY_KEY] = (int(row["user_id"]), str(row["device_id"]).lower())

## Notes

pyproject.toml allows navigator-auth >=1.0.0; the release that first shipped these selectors was not checked.
