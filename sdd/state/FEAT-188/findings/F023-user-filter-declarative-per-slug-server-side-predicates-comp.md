---
id: F023
query_id: "Q040"
type: read
intent: "Server-side user filter injection (never trust inbound $filter)."
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FC-023]
---

# F023 — user_filter: declarative per-slug server-side predicates compiled from identity attributes (FEAT-184)

## Summary

`querysource/auth/user_filter.py` (299 lines) implements exactly "the client filter is injected server-side, never trusting the inbound filter". A slug with `user_filtering=True` carries `user_filter_options = {rules:[{column, attribute, operator: "eq"|"in", required}], program:{restricted, allow_default, attribute}, bypass:[...]}` (Pydantic, `extra="forbid"`). `compile_user_filter(options, program_slug=, principal=, userinfo=, slug=)` returns `UserFilterResult.predicates` (`{column: value | [values]}`) or raises `UserFilterDenied` with a reason code (no_principal, authz_principal, missing_attribute, program_restricted, invalid_attribute); bypass for superuser or listed groups/roles. Attribute paths are dotted and resolve against the typed `QSPrincipal` claims first, then the raw navigator-auth `userinfo` dict — so a claim such as a client/tenant id present in userinfo can drive the filter with no code change.

## Citations

- path: `querysource/auth/user_filter.py`
  lines: 53-60
  symbol: `UserFilterRule`
  excerpt: |
    class UserFilterRule(BaseModel):
        """One column constrained by one identity attribute."""
    
        model_config = ConfigDict(extra="forbid", frozen=True)
        column: str
        attribute: str
        operator: Literal["eq", "in"] = "eq"
        required: bool = True

- path: `querysource/auth/user_filter.py`
  lines: 80-95
  symbol: `ProgramRestriction / UserFilterOptions`
  excerpt: |
    class UserFilterOptions(BaseModel):
        """Validated ``user_filter_options`` document."""
    
        model_config = ConfigDict(extra="forbid", frozen=True)
        rules: tuple[UserFilterRule, ...] = ()
        program: ProgramRestriction = ProgramRestriction()
        bypass: tuple[str, ...] = (SUPERUSER_BYPASS,)
    # (excerpt = lines 89-95)

- path: `querysource/auth/user_filter.py`
  lines: 105-112
  symbol: `UserFilterResult`
  excerpt: |
    @dataclass(frozen=True)
    class UserFilterResult:
        """Outcome of compiling the rules for one caller (allow or bypass)."""
    
        predicates: dict[str, Any] = field(default_factory=dict)
        applied: tuple[str, ...] = ()
        bypassed: bool = False
        bypass_reason: str | None = None

- path: `querysource/auth/user_filter.py`
  lines: 141-153
  symbol: `resolve_attribute`
  excerpt: |
        head, *rest = path.split(".")
        value: Any = None
        if principal is not None and head in _PRINCIPAL_CLAIMS and (not principal.is_authz or head in _AUTHZ_CLAIMS):
            value = getattr(principal, head)
        if (value is None or value == ()) and userinfo:
            value = userinfo.get(head)
        for segment in rest:
            if not isinstance(value, Mapping) or segment not in value:
                return None
            value = value[segment]
    # (excerpt = lines 143-152)

- path: `querysource/auth/user_filter.py`
  lines: 156-169
  symbol: `bypass_reason`
  excerpt: |
        normalized_bypass = {name.strip().lower() for name in options.bypass}
        if SUPERUSER_BYPASS in normalized_bypass and principal.superuser:
            return SUPERUSER_BYPASS
        for group in principal.groups:
            if group.strip().lower() in normalized_bypass:
                return f"group:{group}"
        for role in principal.roles:
            if role.strip().lower() in normalized_bypass:
                return f"role:{role}"
        return None
    # (excerpt = lines 160-169)

- path: `querysource/auth/user_filter.py`
  lines: 243-258
  symbol: `compile_user_filter`
  excerpt: |
    def compile_user_filter(
        options: Mapping[str, Any] | UserFilterOptions | None,
        *,
        program_slug: str | None,
        principal: QSPrincipal | None,
        userinfo: Mapping[str, Any] | None,
        slug: str | None = None,
        logger: logging.Logger | None = None,
    ) -> UserFilterResult:
        """Compile the definition's rules into parser predicates for one caller."""
    # (excerpt = lines 243-252)

- path: `querysource/auth/user_filter.py`
  lines: 271-299
  symbol: `compile_user_filter (rule loop)`
  excerpt: |
            if not _safe_filter_value(value):
                log.warning(
                    "user_filter deny: invalid attribute value type for %s (column %s, slug %s)",
                    rule.attribute, rule.column, slug,
                )
                raise UserFilterDenied(reason_code=REASON_INVALID_ATTRIBUTE, slug=slug)
            if isinstance(value, (list, tuple)) or rule.operator == "in":
                predicates[rule.column] = list(value) if isinstance(value, (list, tuple)) else [value]
            else:
                predicates[rule.column] = value
    # (excerpt = lines 288-297)

- path: `querysource/providers/abstract.py`
  lines: 37-39
  symbol: `BaseProvider.__user_filter_capable__`
  excerpt: |
        #: Only providers whose parser applies the FEAT-184 user-filter step may
        #: serve a ``user_filtering`` definition. Default False = fail closed.
        __user_filter_capable__: bool = False

- path: `querysource/providers/sql.py`
  lines: 42-44
  symbol: `sqlProvider.__user_filter_capable__`
  excerpt: |
        __parser__ = SQLParser
        __user_filter_capable__ = True
        capabilities = qsurl_caps.BASE | {qsurl_caps.ALIAS, qsurl_caps.SORT, qsurl_caps.LIMIT, qsurl_caps.OFFSET}

## Notes

- Only providers with `__user_filter_capable__ = True` may serve a `user_filtering` definition (default False = fail closed; `sqlProvider` sets True). Non-SQL slugs cannot be shared across clients with this mechanism.
- The handler maps `UserFilterDenied` to a generic 403 `access_denied` (`querysource/handlers/service.py` L335-342, FC-003).
- The sessionless "authz" identity only exposes `groups`/`roles` (`_AUTHZ_CLAIMS`, L32): a rule on any other attribute denies for it. An API-key or Entra principal must therefore be a real principal with the needed claims.
- Where the predicates are spliced into the query (the parser step) was not read here; the module docstring says the Cython parser imports it lazily.
