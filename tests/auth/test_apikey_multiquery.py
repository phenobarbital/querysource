"""Scoped API keys for stored MultiQuery, with the real navigator-auth evaluator (FEAT-189)."""

import shutil
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth import conf

from querysource.auth import ResourceType
from querysource.auth.enforcement import build_eval_context, evaluate
from querysource.services import QuerySource

_POLICIES = Path(__file__).resolve().parents[2] / "policies"
_DEVICE = "0b6f2c1e-0000-4000-8000-000000000001"
_ACTIONS = (
    "slug:multi_execute",
    "slug:multi_source",
    "slug:multi_raw",
    "slug:multi_export",
    "slug:multi_write",
    "slug:multi_remote",
)


def _evaluator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *names: str) -> Any:
    """Load copies of the named shipped policy files into the real evaluator."""
    for name in names:
        shutil.copy(_POLICIES / name, tmp_path / name)
    monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", True)
    # QuerySource.setup() writes under the template parser's BASE_DIR; keep it inside tmp_path.
    monkeypatch.setattr("querysource.template.parser.BASE_DIR", tmp_path)
    (tmp_path / "templates").mkdir()
    app = web.Application()
    QuerySource(lazy=True).setup(app)
    return app["policy_evaluator"]


def _key_context(claims: dict) -> Any:
    """Build the evaluation context of a verified API-key request for ``claims``."""
    request = make_mocked_request("GET", "/api/v1/service/queries/report")
    request["authenticated"] = True
    request[conf.AUTH_MECHANISM_KEY] = conf.AUTH_MECHANISM_APIKEY
    request[conf.AUTH_API_KEY_IDENTITY_KEY] = (claims["user_id"], _DEVICE)
    session = {conf.AUTH_SESSION_OBJECT: claims}
    return build_eval_context(userinfo=claims, user=claims, session=session, request=request)


@pytest.mark.asyncio
async def test_shipped_apikeys_policy_denies_every_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped deny outranks ``admin_full_access`` for every MultiQuery action."""
    evaluator = _evaluator(tmp_path, monkeypatch, "defaults.yaml", "apikeys.yaml")
    ctx = _key_context({"user_id": 7, "username": "root", "groups": ["superuser"], "roles": []})
    for action in _ACTIONS:
        decision = await evaluate(evaluator, ctx, ResourceType.SLUG, "report", action)
        assert not decision.allowed, action
        assert decision.matched_policy == "apikey_multiquery_default_deny", action
    decision = await evaluate(evaluator, ctx, ResourceType.SLUG, "report", "slug:execute")
    assert decision.allowed


@pytest.mark.asyncio
async def test_wildcard_baseline_does_not_open_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the shipped deny keeps an ungranted key out when the wildcard baseline is loaded."""
    claims = {"user_id": 7, "username": "reader", "groups": ["readers"], "roles": []}
    guarded, unguarded = tmp_path / "guarded", tmp_path / "unguarded"
    guarded.mkdir()
    unguarded.mkdir()
    evaluator = _evaluator(guarded, monkeypatch, "baseline.yaml", "defaults.yaml", "apikeys.yaml")
    for action in _ACTIONS:
        decision = await evaluate(evaluator, _key_context(claims), ResourceType.SLUG, "report", action)
        assert not decision.allowed, action
        assert decision.matched_policy == "apikey_multiquery_default_deny", action
    evaluator = _evaluator(unguarded, monkeypatch, "baseline.yaml", "defaults.yaml")
    for action in _ACTIONS:
        decision = await evaluate(evaluator, _key_context(claims), ResourceType.SLUG, "report", action)
        assert decision.allowed, action
