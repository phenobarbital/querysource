"""FEAT-196 TASK-1026: a ``!`` resource exclusion in a YAML policy never boots."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from aiohttp import web

from querysource.auth import setup_pbac
from querysource.auth.pbac import _refuse_negated_resources

_POLICY = """
version: "1.0"
defaults:
  effect: deny
policies:
  - name: p
    effect: {effect}
    resources: {resources}
    actions: ["slug:execute"]
    subjects:
      groups: ["g"]
    priority: 1
"""


def _write(tmp_path, resources: str, effect: str = "allow") -> str:
    (tmp_path / "p.yaml").write_text(_POLICY.format(effect=effect, resources=resources))
    return str(tmp_path)


@pytest.mark.parametrize(
    "entry",
    ['"!slug:secret"', '" !slug:secret"', '"!secret"', '"slug:!secret"'],
)
def test_negated_resource_fails_the_bootstrap(tmp_path, caplog, entry) -> None:
    """Every form of a ``!`` entry is refused and logged."""
    app = web.Application()
    with caplog.at_level(logging.ERROR, logger="querysource.auth.pbac"):
        result = setup_pbac(app, policy_dir=_write(tmp_path, f'["slug:*", {entry}]'))
    assert result == (None, None, None)
    assert app.get("security") is None
    assert any(
        "Policy 'p'" in record.getMessage() and "'!' is not supported" in record.getMessage()
        for record in caplog.records
    )


def test_policy_without_exclusion_boots(tmp_path) -> None:
    """The same policy with only ``slug:*`` still boots."""
    app = web.Application()
    result = setup_pbac(app, policy_dir=_write(tmp_path, '["slug:*"]'))
    assert result[0] is not None
    assert app.get("security") is not None


def test_deny_policy_with_exclusion_is_refused(tmp_path) -> None:
    """The refusal does not depend on the effect."""
    result = setup_pbac(
        web.Application(),
        policy_dir=_write(tmp_path, '["slug:*", "!slug:secret"]', effect="deny"),
    )
    assert result == (None, None, None)


def test_strict_boot_raises(monkeypatch, tmp_path) -> None:
    """With QS_PBAC_STRICT_BOOT on, QuerySource.setup raises."""
    from querysource.services import QuerySource

    _write(tmp_path, '["slug:*", "!slug:secret"]')
    (tmp_path / "templates").mkdir()
    monkeypatch.setattr("querysource.template.parser.BASE_DIR", tmp_path)
    monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", True)
    monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr("querysource.services.QS_PBAC_CACHE_TTL", 60)
    monkeypatch.setattr("querysource.services.QS_PBAC_STRICT_BOOT", True)

    qs = QuerySource(lazy=True)
    with pytest.raises(RuntimeError, match="PBAC bootstrap returned None"):
        qs.setup(web.Application())


def test_unreadable_patterns_are_refused() -> None:
    """A policy object without ``_resource_patterns`` is refused (fail closed)."""
    with pytest.raises(ValueError, match="cannot read its resource patterns"):
        _refuse_negated_resources(SimpleNamespace(name="p"))
