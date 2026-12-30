"""Smoke tests for default policy YAML files (TASK-639)."""
from pathlib import Path

import pytest

POLICY_DIR = Path(__file__).parent.parent.parent / "policies"


def _navauth_available():
    """Check if navigator-auth PolicyLoader is importable."""
    try:
        from navigator_auth.abac.policies.evaluator import PolicyLoader  # noqa: F401
        return True
    except (ImportError, Exception):
        return False


@pytest.mark.skipif(not POLICY_DIR.exists(), reason="policies/ not present in dev env")
def test_all_default_files_present():
    """All six expected YAML files must exist under policies/."""
    expected = {
        "defaults.yaml",
        "slugs.yaml",
        "datasources.yaml",
        "drivers.yaml",
        "raw_queries.yaml",
        "superusers.yaml",
    }
    found = {p.name for p in POLICY_DIR.glob("*.yaml")}
    missing = expected - found
    assert not missing, f"Missing default policy files: {missing}"


@pytest.mark.skipif(not POLICY_DIR.exists(), reason="policies/ not present")
def test_yaml_load():
    """Each file must parse as valid YAML with 'version' and 'policies' keys."""
    import yaml
    for path in sorted(POLICY_DIR.glob("*.yaml")):
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data is not None, f"{path.name} parsed as None"
        assert "version" in data, f"{path.name} missing 'version' key"
        assert "policies" in data, f"{path.name} missing 'policies' key"


def test_defaults_has_admin_allow():
    """defaults.yaml must include the admin_full_access policy."""
    import yaml
    p = POLICY_DIR / "defaults.yaml"
    if not p.exists():
        pytest.skip("policies/defaults.yaml not present")
    with open(p) as f:
        data = yaml.safe_load(f)
    names = {pol["name"] for pol in data.get("policies", [])}
    assert "admin_full_access" in names, (
        f"Expected 'admin_full_access' in defaults.yaml policies, got: {names}"
    )


def test_defaults_admin_policy_has_correct_priority():
    """admin_full_access policy must have priority=100 and enforcing=True."""
    import yaml
    p = POLICY_DIR / "defaults.yaml"
    if not p.exists():
        pytest.skip("policies/defaults.yaml not present")
    with open(p) as f:
        data = yaml.safe_load(f)
    pol = next(
        (p for p in data.get("policies", []) if p.get("name") == "admin_full_access"),
        None,
    )
    assert pol is not None
    assert pol.get("priority") == 100, f"Expected priority=100, got {pol.get('priority')}"
    assert pol.get("enforcing") is True, f"Expected enforcing=True, got {pol.get('enforcing')}"


def test_scaffold_files_have_empty_policies():
    """Scaffold files (datasources, drivers, raw_queries, superusers) have empty active list."""
    import yaml
    scaffold_files = [
        "datasources.yaml",
        "drivers.yaml",
        "raw_queries.yaml",
        "superusers.yaml",
    ]
    for fname in scaffold_files:
        p = POLICY_DIR / fname
        if not p.exists():
            pytest.skip(f"policies/{fname} not present")
        with open(p) as f:
            data = yaml.safe_load(f)
        assert data.get("policies") == [], (
            f"{fname} should have an empty policies list, got: {data.get('policies')}"
        )


def test_slugs_management_closed_by_default():
    """slugs.yaml denies slug:view/slug:manage to everyone and re-allows only superuser."""
    import yaml
    p = POLICY_DIR / "slugs.yaml"
    if not p.exists():
        pytest.skip("policies/slugs.yaml not present")
    with open(p) as f:
        data = yaml.safe_load(f)
    policies = {pol["name"]: pol for pol in data["policies"]}
    deny = policies["deny_management_by_default"]
    allow = policies["management_groups_allow"]
    for pol in (deny, allow):
        assert pol["resources"] == ["slug:*"]
        assert set(pol["actions"]) == {"slug:view", "slug:manage"}
    assert deny["effect"] == "deny"
    assert deny["subjects"]["groups"] == ["*"]
    assert allow["effect"] == "allow"
    assert allow["subjects"]["groups"] == ["superuser"]
    # baseline (1) < deny < allow < admin_full_access (100)
    assert 1 < deny["priority"] < allow["priority"] < 100


@pytest.mark.skipif(not _navauth_available(), reason="navigator-auth not available or incompatible")
def test_loader_parses_all_files():
    """PolicyLoader must load every policy declared under policies/."""
    if not POLICY_DIR.exists():
        pytest.skip("policies/ not present")
    import yaml
    from navigator_auth.abac.policies.evaluator import PolicyLoader

    declared = [
        pol["name"]
        for path in POLICY_DIR.glob("*.yaml")
        for pol in yaml.safe_load(path.read_text())["policies"]
    ]
    loaded = [policy.name for policy in PolicyLoader.load_from_directory(POLICY_DIR)]
    assert sorted(loaded) == sorted(declared)


@pytest.mark.skipif(not _navauth_available(), reason="navigator-auth not available or incompatible")
def test_shipped_policies_boot():
    """setup_pbac accepts the shipped policy directory."""
    if not POLICY_DIR.exists():
        pytest.skip("policies/ not present")
    from aiohttp import web

    from querysource.auth import setup_pbac
    from querysource.auth.pbac import clear_pbac_runtime

    app = web.Application()
    try:
        pdp, evaluator, guardian = setup_pbac(app, policy_dir=str(POLICY_DIR))
        assert pdp is not None and evaluator is not None and guardian is not None
    finally:
        clear_pbac_runtime()


def test_defaults_admin_policy_grants_describe_actions():
    """FEAT-148: admin_full_access grants slug:describe and slug:describe_raw."""
    import yaml
    p = POLICY_DIR / "defaults.yaml"
    if not p.exists():
        pytest.skip("policies/defaults.yaml not present")
    with open(p) as f:
        data = yaml.safe_load(f)
    pol = next(
        (pol for pol in data.get("policies", []) if pol.get("name") == "admin_full_access"),
        None,
    )
    assert pol is not None
    actions = set(pol.get("actions", []))
    assert "slug:describe" in actions
    assert "slug:describe_raw" in actions


def test_defaults_admin_policy_grants_management_actions():
    """FEAT-182: admin_full_access grants slug:view, slug:manage and driver:query."""
    import yaml
    p = POLICY_DIR / "defaults.yaml"
    if not p.exists():
        pytest.skip("policies/defaults.yaml not present")
    with open(p) as f:
        data = yaml.safe_load(f)
    pol = next(
        (pol for pol in data.get("policies", []) if pol.get("name") == "admin_full_access"),
        None,
    )
    assert pol is not None
    actions = set(pol.get("actions", []))
    assert {"slug:view", "slug:manage", "driver:query"} <= actions


def test_dba_policy():
    """FEAT-185: dba may read and list datasources, and nothing else."""
    import yaml

    with open(POLICY_DIR / "defaults.yaml") as f:
        data = yaml.safe_load(f)
    pol = next(p for p in data["policies"] if p["name"] == "dba_datasource_management")
    assert pol["effect"] == "allow"
    assert pol["resources"] == ["datasource:*"]
    assert set(pol["actions"]) == {"datasource:read", "datasource:list"}
    assert pol["subjects"] == {"groups": ["dba"]}
    assert pol["priority"] == 50
    assert not pol.get("enforcing")
