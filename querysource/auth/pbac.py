"""
querysource.auth.pbac — PBAC bootstrap for QuerySource.

Initialises navigator-auth's PBAC engine (PDP / PolicyEvaluator / Guardian)
and registers them on the aiohttp app.

IMPORTANT: This module must NOT be imported by the module loader at startup
when QS_PBAC_ENABLED=False. All navigator-auth imports happen lazily, inside
``setup_pbac()`` itself.

See FEAT-091 (pbac-support) spec §2 for the bootstrap design.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import yaml
from aiohttp import web

from querysource.auth.credentials import CredentialResolver

if TYPE_CHECKING:
    from navigator_auth.abac.guardian import Guardian
    from navigator_auth.abac.pdp import PDP
    from navigator_auth.abac.policies.evaluator import PolicyEvaluator


@dataclass(frozen=True)
class PBACRuntime:
    """Guardian + evaluator registered by the last successful setup_pbac()."""

    guardian: Any
    evaluator: Any


_RUNTIME: PBACRuntime | None = None


def get_pbac_runtime() -> PBACRuntime | None:
    """Return the registered runtime, or None when setup_pbac() never succeeded in this process."""
    return _RUNTIME


def clear_pbac_runtime() -> None:
    """Forget the registered runtime (tests / app shutdown)."""
    global _RUNTIME
    _RUNTIME = None


def _set_pbac_runtime(guardian: Any, evaluator: Any) -> None:
    """Record the runtime; called only from setup_pbac() success branches."""
    global _RUNTIME
    _RUNTIME = PBACRuntime(guardian=guardian, evaluator=evaluator)


def _refuse_negated_resources(policy: Any) -> None:
    """Refuse a policy that lists a ``!`` resource exclusion.

    Args:
        policy: A policy read by navigator-auth's ``PolicyLoader``.

    Raises:
        ValueError: A resource entry starts with ``!``, or the policy's
            resource patterns cannot be read.
    """
    # SECURITY (FEAT-196): navigator-auth's PolicyLoader ignores "!" entries, so
    # an ALLOW would grant what its author meant to exclude.
    patterns = getattr(policy, "_resource_patterns", None)  # noqa: SLF001
    if not isinstance(patterns, list):
        raise ValueError(
            f"Policy '{policy.name}': cannot read its resource patterns to check for '!' exclusions"
        )
    for entry in patterns:
        rtype = getattr(entry.resource_type, "value", entry.resource_type)
        if str(rtype).strip().startswith("!") or str(entry.pattern).strip().startswith("!"):
            raise ValueError(
                f"Policy '{policy.name}' lists the resource exclusion "
                f"'{rtype}:{entry.pattern}': '!' is not supported in YAML policies; "
                "write a separate deny policy with a higher priority"
            )


def _check_all_loaded(policies: list, policy_path: Path) -> None:
    """Refuse a directory with a declared policy that the loader did not return.

    Args:
        policies: The policies read by navigator-auth's ``PolicyLoader``.
        policy_path: The directory they were read from.

    Raises:
        ValueError: At least one declared policy was not loaded.
    """
    # SECURITY (FEAT-196): PolicyLoader logs and skips a policy it cannot read,
    # so a DENY could disappear while the service still boots.
    from .query_scope import QUERY_CONDITIONS

    loaded = {str(policy.name): policy for policy in policies}
    declared: Counter[str] = Counter()
    for path in (*policy_path.glob("*.yaml"), *policy_path.glob("*.yml")):
        for entry in yaml.safe_load(path.read_text()).get("policies", []):
            name = str(entry.get("name"))
            declared[name] += 1
            conditions = entry.get("conditions") or {}
            for key in QUERY_CONDITIONS.intersection(conditions):
                if key not in getattr(loaded.get(name), "conditions", {}):
                    raise ValueError(f"Policy {name!r} requires navigator-auth support for {key}")
    missing = declared - Counter(str(policy.name) for policy in policies)
    if missing:
        raise ValueError(f"Policies declared in {policy_path} were not loaded: {', '.join(sorted(missing))}")


def _check_policies(policies: list, adapter: Any) -> None:
    """Refuse a policy set with a repeated name, a ``!`` resource exclusion or an unsupported restriction.

    Args:
        policies: The policies read from the YAML directory.
        adapter: navigator-auth's ``PolicyAdapter``.

    Raises:
        ValueError: A name is repeated, a resource entry starts with ``!``, or the adapter rejects a policy.
    """
    names: set[str] = set()
    for policy in policies:
        if policy.name in names:
            raise ValueError(f"Policy name '{policy.name}' is declared twice")
        names.add(policy.name)
        _refuse_negated_resources(policy)
        result = adapter.from_policy(policy)
        if result.skipped:
            raise ValueError(f"Policy '{policy.name}' cannot be loaded: {result.reason}")


def setup_pbac(
    app: web.Application,
    policy_dir: str = "policies",
    cache_ttl: int = 300,
) -> tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]:
    """Initialise navigator-auth PBAC and register it on the aiohttp app.

    Side effects (only when initialisation succeeds):
      ``app['security']``           = Guardian instance
      ``app['abac']``               = PDP instance
      ``app['policy_evaluator']``   = PolicyEvaluator instance
      ``app['credential_resolver']``= CredentialResolver instance

    Idempotent: if ``app['security']`` is already populated by a parent
    stack (e.g. navigator-api invoked ``PDP.setup(app)`` first), QuerySource
    reuses the existing instances instead of recreating them.

    NOTE: This function does NOT call ``pdp.setup(app)``.  That method
    installs navigator-auth's ABAC middleware and REST endpoints which the
    spec explicitly excludes from QuerySource — handlers enforce directly.

    Args:
        app: The aiohttp ``web.Application``.
        policy_dir: Path to directory containing ``*.yaml`` policy files.
        cache_ttl: Policy-decision cache TTL in seconds (default 300).

    Returns:
        ``(pdp, evaluator, guardian)`` — all non-None on success.
        Returns ``(None, None, None)`` on any error (logs but does not raise).
    """
    _log = logging.getLogger("querysource.auth.pbac")

    # ── Idempotency check ──────────────────────────────────────────────────
    existing_guardian = app.get("security")
    existing_evaluator = app.get("policy_evaluator")
    if existing_guardian is not None and existing_evaluator is not None:
        _log.info("PBAC: reusing pre-existing Guardian/PolicyEvaluator from app")
        # Still ensure credential_resolver is registered (QS-specific).
        if "credential_resolver" not in app:
            app["credential_resolver"] = CredentialResolver(logger=_log)
        _set_pbac_runtime(existing_guardian, existing_evaluator)
        return (app.get("abac"), existing_evaluator, existing_guardian)

    # ── Lazy navigator-auth imports ────────────────────────────────────────
    try:
        from navigator_auth.abac.guardian import Guardian
        from navigator_auth.abac.pdp import PDP
        from navigator_auth.abac.policies.adapter import PolicyAdapter
        from navigator_auth.abac.policies.evaluator import PolicyLoader
        from navigator_auth.abac.storages.yaml_storage import YAMLStorage
    except ImportError as exc:
        _log.error("PBAC bootstrap failed: navigator-auth not importable: %s", exc)
        return (None, None, None)

    # ── Load policies from YAML directory ─────────────────────────────────
    try:
        policy_path = Path(policy_dir)
        if not policy_path.is_dir():
            raise FileNotFoundError(f"Missing policy directory: {policy_path}")

        # Create YAMLStorage (PDP uses it for reload hot-path)
        storage = YAMLStorage(directory=str(policy_path))

        # Load policies synchronously using PolicyLoader
        policies = PolicyLoader.load_from_directory(policy_path)
    except Exception as exc:
        _log.error("PBAC bootstrap failed during policy load: %s", exc)
        return (None, None, None)

    # ── Build PDP + PolicyEvaluator ────────────────────────────────────────
    try:
        # Policies are loaded into the evaluator below, not passed as
        # ``policies=``: the PDP keeps those across reload_policies() on top of
        # what storage reloads, which would index each YAML policy twice and keep
        # a removed grant active. The two checks ``policies=`` made stay here.
        _check_all_loaded(policies, policy_path)
        _check_policies(policies, PolicyAdapter)
        pdp = PDP(storage=storage)

        # Use the PDP's public ``evaluator`` property (returns the same internal
        # PolicyEvaluator the PDP uses internally). Falls back to the private
        # ``_evaluator`` attribute for older navigator-auth versions where the
        # property did not yet exist.
        evaluator = getattr(pdp, "evaluator", None)
        if evaluator is None:
            evaluator = pdp._evaluator  # noqa: SLF001

        # Set TTL on the evaluator. The real attribute used by the cache lookup
        # is ``_cache_ttl`` (see PolicyEvaluator.__init__). We guard with
        # ``hasattr`` so a future rename in navigator-auth raises a loud warning
        # instead of silently no-op'ing the cache TTL setting.
        if hasattr(evaluator, "_cache_ttl"):
            evaluator._cache_ttl = cache_ttl  # noqa: SLF001
        else:
            _log.warning(
                "PBAC: PolicyEvaluator has no '_cache_ttl' attribute; "
                "cache TTL setting (%ds) will be ignored. Verify navigator-auth "
                "version compatibility.",
                cache_ttl,
            )
        # NOTE: do NOT set evaluator._default_effect to a PolicyEffect enum here.
        # The Rust-backed evaluator requires a string, not a Python enum; the
        # evaluator already defaults to "deny" via its own internal constant.
        # Setting it to PolicyEffect.DENY causes a PyO3 type error at evaluation
        # time: "argument 'default_effect': 'PolicyEffect' object cannot be
        # converted to 'PyString'".

        if policies:
            evaluator.load_policies(policies)

        guardian = Guardian(pdp=pdp)
    except Exception as exc:
        _log.error("PBAC bootstrap failed building PDP/Guardian: %s", exc)
        return (None, None, None)

    # ── Register on app ───────────────────────────────────────────────────
    app["security"] = guardian
    app["abac"] = pdp
    # QS builds the PDP without PDP.setup(), so it owns the shared audit sink.
    if not app.on_cleanup.frozen:
        app.on_cleanup.append(pdp.on_cleanup)
    app["policy_evaluator"] = evaluator
    app["credential_resolver"] = CredentialResolver(logger=_log)
    _set_pbac_runtime(guardian, evaluator)

    _log.info(
        "PBAC enabled: %d policies loaded from %s, cache_ttl=%ds",
        len(policies) if policies else 0,
        policy_dir,
        cache_ttl,
    )
    return (pdp, evaluator, guardian)
