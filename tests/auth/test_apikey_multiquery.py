"""Scoped API keys for stored MultiQuery, with the real navigator-auth evaluator (FEAT-189)."""

import json
import logging
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth import conf
from navigator_auth.abac.policies.resource_policy import ResourcePolicy

from querysource.auth import ResourceType
from querysource.auth.enforcement import build_eval_context, evaluate
from querysource.handlers.multi import QueryHandler
from querysource.queries.multi import pipeline_capabilities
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


_NIL = "00000000-0000-0000-0000-000000000000"
_QUERIES = {"child": {"slug": "report_child"}}
_WRITE = {"Output": [{"Table": {"table": "t"}}]}
_ALLOW_ALL = """
  - name: allow_everything
    effect: allow
    resources: ["slug:*"]
    actions: ["slug:multi_execute"]
    subjects:
      groups: ["readers"]
    priority: {priority}
    enforcing: true
"""


def _grant(action: str, slug: str = "report", **overrides: Any) -> str:
    """Return one policy entry: by default a device-pinned, enforcing, priority-600 allow."""
    policy = {
        "name": f"grant_{action.split(':')[1]}",
        "effect": "allow",
        "resources": [f"slug:{slug}"],
        "actions": [action],
        "subjects": {"auth_methods": ["apikey"], "api_keys": [{"user_id": 7, "device_id": _DEVICE}]},
        "priority": 600,
        "enforcing": True,
    }
    policy.update(overrides)
    # JSON is valid YAML, so the entry is one flow mapping.
    return f"\n  - {json.dumps(policy)}\n"


def _handler_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *policies: str,
    shipped: bool = True,
) -> tuple[QueryHandler, web.Request]:
    """Build the handler and a verified keyed request against the real evaluator."""
    names = ["defaults.yaml", "apikeys.yaml"] if shipped else ["defaults.yaml"]
    if policies:
        (tmp_path / "zz_test.yaml").write_text(
            'version: "1.0"\ndefaults:\n  effect: deny\npolicies:\n' + "".join(policies)
        )
    evaluator = _evaluator(tmp_path, monkeypatch, *names)
    app = web.Application()
    app["security"] = object()
    app["policy_evaluator"] = evaluator
    request = make_mocked_request("GET", "/api/v1/service/queries/report", app=app)
    claims = {"user_id": 7, "username": "reader", "groups": ["readers"], "roles": []}
    request["authenticated"] = True
    request[conf.AUTH_MECHANISM_KEY] = conf.AUTH_MECHANISM_APIKEY
    request[conf.AUTH_API_KEY_IDENTITY_KEY] = (7, _DEVICE)
    request["user_session"] = {conf.AUTH_SESSION_OBJECT: claims}
    request["qs_definition"] = SimpleNamespace(identity=SimpleNamespace(slug="report"))
    handler = QueryHandler.__new__(QueryHandler)
    handler.logger = logging.getLogger("test_apikey_multiquery")
    return handler, request


async def _refused(
    handler: QueryHandler,
    request: web.Request,
    error: type[web.HTTPException],
    queries: dict = _QUERIES,
    options: dict | None = None,
) -> None:
    """Assert the key decision raises exactly ``error`` and records no capabilities."""
    with pytest.raises(error):
        await handler._authorize_key(request, queries, {}, [], options or {})
    assert "qs_capabilities" not in request


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key, value",
    [
        (conf.AUTH_API_KEY_IDENTITY_KEY, None),
        (conf.AUTH_API_KEY_IDENTITY_KEY, (8, _DEVICE)),
        (conf.AUTH_API_KEY_IDENTITY_KEY, ("7", _DEVICE)),
        (conf.AUTH_API_KEY_IDENTITY_KEY, (7, _NIL)),
        (conf.AUTH_API_KEY_IDENTITY_KEY, (7, "not-a-uuid")),
        (conf.AUTH_MECHANISM_KEY, "bearer"),
        ("authenticated", False),
        ("user_session", None),
        ("qs_definition", None),
    ],
)
async def test_missing_key_evidence_is_403(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    value: Any,
) -> None:
    """Absent or inconsistent request evidence is refused even with a grant loaded."""
    handler, request = _handler_request(tmp_path, monkeypatch, _grant("slug:multi_execute"))
    request[key] = value
    await _refused(handler, request, web.HTTPForbidden)


@pytest.mark.asyncio
async def test_unknown_step_is_403(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A step the classifier does not know is refused."""
    handler, request = _handler_request(tmp_path, monkeypatch, _grant("slug:multi_execute"))
    await _refused(handler, request, web.HTTPForbidden, options={"Output": [{"Mystery": {}}]})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "queries, action",
    [
        ({"child": {"query": "SELECT 1"}}, "slug:multi_raw"),
        ({"child": {"slug": "report_child", "remote": True}}, "slug:multi_remote"),
    ],
)
async def test_reserved_capability_is_403_even_when_granted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    queries: dict,
    action: str,
) -> None:
    """Raw and remote children stay refused in Phase 1."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute"),
        _grant(action),
    )
    await _refused(handler, request, web.HTTPForbidden, queries=queries)


@pytest.mark.asyncio
async def test_probe_refuses_unpinned_policies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the shipped deny, an allow-all policy opens nothing."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _ALLOW_ALL.format(priority=600),
        shipped=False,
    )
    await _refused(handler, request, web.HTTPForbidden)


@pytest.mark.asyncio
async def test_synthetic_allow_is_403(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A broad allow above the shipped deny also admits the synthetic device."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute"),
        _ALLOW_ALL.format(priority=700),
    )
    await _refused(handler, request, web.HTTPForbidden)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "raises",
        "engine_error",
        "unnamed",
        "duplicate_name",
        "duplicate_default_deny",
        "nil_selector",
        "no_evaluator",
        "no_index",
    ],
)
async def test_policy_evidence_failure_is_403(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """Errored, unmatched, ambiguous or unavailable evidence never decides a run."""
    policies = [_grant("slug:multi_execute")]
    if failure == "nil_selector":
        policies.append(
            _grant(
                "slug:multi_execute",
                name="nil_selector",
                slug="unrelated",
                subjects={"auth_methods": ["apikey"], "api_keys": [{"user_id": 9, "device_id": _NIL}]},
            )
        )
    handler, request = _handler_request(tmp_path, monkeypatch, *policies)
    evaluator = request.app["policy_evaluator"]
    if failure == "raises":
        monkeypatch.setattr(type(evaluator), "check_access", MagicMock(side_effect=RuntimeError("boom")))
    elif failure == "engine_error":
        monkeypatch.setattr(
            "navigator_auth.abac.policies.evaluator.evaluate_single",
            MagicMock(side_effect=RuntimeError("boom")),
        )
    elif failure == "unnamed":
        result = SimpleNamespace(allowed=False, matched_policy=None, reason="default")
        monkeypatch.setattr(type(evaluator), "check_access", MagicMock(return_value=result))
    elif failure == "no_evaluator":
        del request.app["policy_evaluator"]
    elif failure == "no_index":
        monkeypatch.delattr(evaluator, "_index")
    elif failure.startswith("duplicate"):
        # A second, different policy object under a name already loaded (the YAML loader rejects this).
        name = "grant_multi_execute" if failure == "duplicate_name" else "apikey_multiquery_default_deny"
        evaluator.load_policies(
            [
                ResourcePolicy(
                    name=name,
                    resources=["slug:unrelated"],
                    actions=["slug:multi_execute"],
                    priority=1,
                )
            ]
        )
    await _refused(handler, request, web.HTTPForbidden)


@pytest.mark.asyncio
async def test_owner_wide_grant_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A grant for every key of an owner is not a device grant."""
    subjects = {"auth_methods": ["apikey"], "api_keys": [{"user_id": 7}]}
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute", subjects=subjects),
    )
    await _refused(handler, request, web.HTTPForbidden)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides, error",
    [
        ({"resources": ["slug:*"]}, web.HTTPForbidden),
        ({"resources": ["slug:repor?"]}, web.HTTPForbidden),
        ({"actions": []}, web.HTTPForbidden),
        ({"actions": ["slug:*"]}, web.HTTPNotFound),
        ({"enforcing": False}, web.HTTPNotFound),
        ({"priority": 500}, web.HTTPNotFound),
        ({"priority": 400}, web.HTTPNotFound),
        (
            {"subjects": {"api_keys": [{"user_id": 7, "device_id": _DEVICE}]}},
            web.HTTPForbidden,
        ),
    ],
)
async def test_effective_allow_requires_exact_grant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict,
    error: type[web.HTTPException],
) -> None:
    """Anything looser or weaker than an exact grant does not open the pipeline."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute", **overrides),
    )
    await _refused(handler, request, error)


@pytest.mark.asyncio
async def test_capability_denied_is_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Execute alone does not grant a write step."""
    handler, request = _handler_request(tmp_path, monkeypatch, _grant("slug:multi_execute"))
    await _refused(handler, request, web.HTTPNotFound, options=_WRITE)


@pytest.mark.asyncio
async def test_exact_grants_set_capabilities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Matching grants for every needed action pass and record the capabilities."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute"),
        _grant("slug:multi_write"),
    )
    await handler._authorize_key(request, _QUERIES, {}, [], _WRITE)
    assert request["qs_capabilities"] == pipeline_capabilities(_QUERIES, {}, [], _WRITE)
    assert request["qs_capabilities"] == {"slug:multi_execute", "slug:multi_write"}
    assert _DEVICE not in caplog.text
