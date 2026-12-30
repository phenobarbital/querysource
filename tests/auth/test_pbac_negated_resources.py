"""FEAT-196 TASK-1026: a ``!`` resource exclusion in a YAML policy never boots."""
from __future__ import annotations

import logging
from pathlib import Path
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


def _write(tmp_path: Path, resources: str, effect: str = "allow") -> str:
    """Write a one-policy directory and return its path."""
    (tmp_path / "p.yaml").write_text(_POLICY.format(effect=effect, resources=resources))
    return str(tmp_path)


@pytest.mark.parametrize(
    ("entry", "shown"),
    [
        ('"!slug:secret"', "'!slug:secret'"),
        ('" !slug:secret"', "' !slug:secret'"),
        ('"!secret"', "'*:!secret'"),
        ('"slug:!secret"', "'slug:!secret'"),
    ],
)
def test_negated_resource_fails_the_bootstrap(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, entry: str, shown: str
) -> None:
    """Every form of a ``!`` entry is refused and logged."""
    app = web.Application()
    with caplog.at_level(logging.ERROR, logger="querysource.auth.pbac"):
        result = setup_pbac(app, policy_dir=_write(tmp_path, f'["slug:*", {entry}]'))
    assert result == (None, None, None)
    assert app.get("security") is None
    assert f"Policy 'p' lists the resource exclusion {shown}: '!' is not supported" in caplog.text


def test_policy_without_exclusion_boots(tmp_path: Path) -> None:
    """The same policy with only ``slug:*`` still boots."""
    app = web.Application()
    result = setup_pbac(app, policy_dir=_write(tmp_path, '["slug:*"]'))
    assert result[0] is not None
    assert app.get("security") is not None


def test_deny_policy_with_exclusion_is_refused(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The refusal does not depend on the effect."""
    with caplog.at_level(logging.ERROR, logger="querysource.auth.pbac"):
        result = setup_pbac(
            web.Application(),
            policy_dir=_write(tmp_path, '["slug:*", "!slug:secret"]', effect="deny"),
        )
    assert result == (None, None, None)
    assert "Policy 'p' lists the resource exclusion '!slug:secret'" in caplog.text


@pytest.mark.parametrize("effect", ["allow", "deny"])
@pytest.mark.parametrize("entry", ["5", "null"])
def test_policy_dropped_by_the_loader_fails_the_bootstrap(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, effect: str, entry: str
) -> None:
    """A policy navigator-auth cannot load is refused instead of silently dropped."""
    app = web.Application()
    with caplog.at_level(logging.ERROR, logger="querysource.auth.pbac"):
        result = setup_pbac(app, policy_dir=_write(tmp_path, f'["slug:*", {entry}]', effect=effect))
    assert result == (None, None, None)
    assert app.get("security") is None
    assert "PBAC bootstrap failed" in caplog.text
    assert "were not loaded: p" in caplog.text


def test_policy_entry_that_is_not_a_mapping_fails_the_bootstrap(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A stray scalar in the ``policies`` list never boots (the loader itself raises)."""
    (tmp_path / "p.yml").write_text('version: "1.0"\npolicies:\n  - just-a-string\n')
    with caplog.at_level(logging.ERROR, logger="querysource.auth.pbac"):
        result = setup_pbac(web.Application(), policy_dir=str(tmp_path))
    assert result == (None, None, None)
    assert "PBAC bootstrap failed during policy load" in caplog.text


def test_strict_boot_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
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
