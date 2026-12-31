"""Scoped API keys for stored MultiQuery, with the real navigator-auth evaluator (FEAT-189)."""

import json
import logging
import shutil
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from navigator_auth import conf
from navigator_auth.abac.guardian import Guardian
from navigator_auth.abac.policies.resource_policy import ResourcePolicy
from navigator_auth.backends import APIKeyAuth
from navigator_session import get_session as real_get_session
from navigator_session.conf import SESSION_KEY, SESSION_STORAGE
from navigator_session.middleware import session_middleware
from navigator_session.storages.redis import RedisStorage

from querysource.auth import ResourceType
from querysource.auth.enforcement import build_eval_context, evaluate
from querysource.exceptions import QueryAccessDenied
from querysource.handlers import multi as handler_module
from querysource.handlers.multi import QueryHandler
from querysource.providers.db import dbProvider
from querysource.queries.multi import MultiQS, pipeline_capabilities
from querysource.queries.multi.sources.executors import LocalExecutor
from querysource.semantic.exceptions import SemanticFieldDenied
from querysource.services import QuerySource
from querysource.tenants import QueryIdentity, TenantRegistry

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
        ({"resources": ["slug:rep*"]}, web.HTTPForbidden),
        ({"resources": ["slug:repor?"]}, web.HTTPForbidden),
        ({"resources": ["slug:*"], "actions": ["slug:multi_execute", "slug:multi_write"]}, web.HTTPForbidden),
        ({"resources": ["slug:*"], "actions": ["*"]}, web.HTTPForbidden),
        (
            {
                "resources": ["slug:*"],
                "subjects": {
                    "auth_methods": ["apikey"],
                    "api_keys": [{"user_id": 7, "device_id": _DEVICE}, {"user_id": 8}],
                },
            },
            web.HTTPForbidden,
        ),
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
async def test_effective_allow_requires_scoped_grant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict,
    error: type[web.HTTPException],
) -> None:
    """Partial patterns, mixed wildcard actions and weak grants do not open the pipeline."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute", **overrides),
    )
    await _refused(handler, request, error)


@pytest.mark.asyncio
async def test_grant_with_extra_wildcard_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An exact parent grant is refused when the same policy also lists a wildcard slug."""
    handler, request = _handler_request(
        tmp_path,
        monkeypatch,
        _grant("slug:multi_execute", resources=["slug:report", "slug:*"]),
    )
    await _refused(handler, request, web.HTTPForbidden)


@pytest.mark.asyncio
async def test_wildcard_execute_matches_multiple_parents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A single device grant covers current and future stored parents."""
    handler, request = _handler_request(tmp_path, monkeypatch, _grant("slug:multi_execute", slug="*"))
    for parent in ("Roadshows_projected_exec", "another_report"):
        request["qs_definition"].identity.slug = parent
        await handler._authorize_key(request, _QUERIES, {}, [], {})
        assert request.pop("qs_capabilities") == {"slug:multi_execute"}


@pytest.mark.asyncio
@pytest.mark.parametrize("slug", ["*", "report"])
@pytest.mark.parametrize(
    "action, files, options",
    [
        ("slug:multi_source", {"input": {}}, {}),
        ("slug:multi_write", {}, _WRITE),
        ("slug:multi_export", {}, {"Output": [{"ToS3": {}}]}),
    ],
)
async def test_wildcard_execute_keeps_secondary_grants_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str, files: dict, options: dict, slug: str
) -> None:
    """Every extra capability still needs a separate grant on the actual parent."""
    handler, request = _handler_request(
        tmp_path, monkeypatch, _grant("slug:multi_execute", slug="*"), _grant(action, slug=slug)
    )
    if slug == "*":
        with pytest.raises(web.HTTPForbidden):
            await handler._authorize_key(request, _QUERIES, files, [], options)
        assert "qs_capabilities" not in request
    else:
        await handler._authorize_key(request, _QUERIES, files, [], options)
        assert request["qs_capabilities"] == {"slug:multi_execute", action}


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


_PATH = "/api/v1/service/queries/report"
_V3 = "/api/v3/queries/report"
_OWNER = """
  - name: owner
    effect: allow
    resources: {resources}
    actions: ["slug:execute"]
    subjects:
      groups: ["readers"]
    priority: 10
  - name: owner_datasources
    effect: allow
    resources: ["datasource:db", "driver:db"]
    actions: ["datasource:use", "driver:use"]
    subjects:
      groups: ["readers"]
    priority: 10
"""
_CHILDREN = ("child_a", "child_b")
_PIPELINE = {"queries": {"a": {"slug": "child_a"}, "b": {"slug": "child_b"}}}


def _owner(*slugs: str) -> str:
    """Return the owner's own permission to execute ``slugs``."""
    return _OWNER.format(resources=json.dumps([f"slug:{slug}" for slug in slugs]))


@pytest_asyncio.fixture
async def keyed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Callable]:
    """Serve the production routes with the real evaluator; fake only what leaves the process.

    Yields a factory: it loads the given policy entries beside the shipped files and serves
    ``pipeline`` as the stored definition of ``report`` (or ``sales_report`` for Power BI).
    Children run through the real
    ``ThreadQuery`` join with their local executor replaced.
    """
    clients: list = []

    async def build(
        *grants: str,
        pipeline: dict = _PIPELINE,
        owner: tuple[str, ...] = ("report", *_CHILDREN),
        groups: tuple[str, ...] = ("readers",),
        denied: tuple[str, ...] = (),
        outer: tuple = (),
        pbac: bool = True,
        real_path: bool = False,
        powerbi: bool = False,
        powerbi_network_only: bool = False,
        device: str = _DEVICE,
        program_ids: dict[str, int] | None = None,
    ) -> SimpleNamespace:
        for name in ("defaults.yaml", "apikeys.yaml"):
            shutil.copy(_POLICIES / name, tmp_path / name)
        (tmp_path / "zz_test.yaml").write_text(
            'version: "1.0"\ndefaults:\n  effect: deny\npolicies:\n' + "".join((_owner(*owner), *grants))
        )
        monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
        monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", pbac)
        monkeypatch.setattr("querysource.template.parser.BASE_DIR", tmp_path)
        (tmp_path / "templates").mkdir(exist_ok=True)
        app = web.Application()
        if powerbi or powerbi_network_only:
            networks = pytest.importorskip("navigator_auth.abac.networks")
            from navigator_auth.authorizations import SubnetAuthzHandler

            if powerbi:
                shutil.copy(_POLICIES.parent / "docs" / "powerbi_multiquery.yaml", tmp_path)
            app[networks.SOURCE_NETWORKS] = {
                "powerbi": SubnetAuthzHandler(allowed=["192.0.2.0/24"], proxies=["127.0.0.1"])
            }
        QuerySource(lazy=True).setup(app)
        app.on_startup.clear()
        app.on_shutdown.clear()
        registry = TenantRegistry()
        app["qs_tenant_registry"] = registry

        def stored(slug: str, **runtime: Any) -> SimpleNamespace:
            identity = QueryIdentity(store=registry.resolve(None), slug=slug)
            if real_path and slug in _CHILDREN:
                runtime.update(
                    query_raw="SELECT * FROM child_rows {where_cond}",
                    is_raw=False,
                    user_filtering=True,
                    user_filter_options={
                        "rules": [{"column": "tenant_id", "attribute": "tenant_id"}],
                    },
                )
            definition = {
                "query_slug": slug,
                "provider": "db",
                "query_raw": "",
                "attributes": {},
                "conditions": {},
                "cond_definition": {},
                "filtering": {},
                "fields": [],
                "ordering": [],
                "grouping": [],
                "program_slug": "default",
                "program_id": (program_ids or {}).get(slug, 1),
                "is_raw": False,
                "is_cached": False,
                "cache_timeout": 3600,
                **runtime,
            }
            return SimpleNamespace(
                identity=identity,
                runtime=SimpleNamespace(**definition),
                revision="r",
            )

        parent = stored("sales_report" if powerbi else "report", provider="multi", query_raw=json.dumps(pipeline))

        async def get(identity: QueryIdentity) -> SimpleNamespace:
            return parent if identity.slug == parent.identity.slug else stored(identity.slug, provider="db")

        repo = SimpleNamespace(registry=registry, get=AsyncMock(side_effect=get))
        app["qs_definition_repository"] = repo
        monkeypatch.setattr(MultiQS, "get_definition_repository", AsyncMock(return_value=repo))
        audit = AsyncMock()
        if pbac:
            monkeypatch.setattr(app["abac"]._auditlog, "log", audit)

        backend = APIKeyAuth(user_model=MagicMock())
        claims = {"user_id": 7, "username": "reader", "groups": list(groups), "roles": []}

        async def authorize(request: web.Request, *args: Any, **kwargs: Any) -> dict:
            request[conf.AUTH_API_KEY_IDENTITY_KEY] = (7, device)
            return {conf.AUTH_SESSION_OBJECT: claims, backend.session_key_property: "id"}

        backend.authorize = AsyncMock(side_effect=authorize)
        backend.verify_exceptions = AsyncMock(return_value=False)
        backend.create_user = AsyncMock(return_value=SimpleNamespace())
        backend._record_usage = AsyncMock()

        @web.middleware
        async def session_caller(request: web.Request, handler: Callable) -> web.StreamResponse:
            """Stand in for the session middleware: the guardian requires its mark."""
            if "X-API-KEY" not in request.headers:
                request["authenticated"] = True
            return await handler(request)

        app.middlewares.extend([*outer, backend.auth_middleware, session_caller])
        session = {conf.AUTH_SESSION_OBJECT: claims}

        async def get_session(request: web.Request, *args: Any, **kwargs: Any) -> dict | None:
            """A key has no session; only a cookie caller does."""
            return None if "X-API-KEY" in request.headers else session

        monkeypatch.setattr("querysource.handlers.abstract.get_session", get_session)
        monkeypatch.setattr("navigator_auth.abac.guardian.get_session", get_session)

        started: list = []
        db_calls: list = []

        async def execute(self: LocalExecutor, name: str, query: dict, queue: Any, request: Any, **kwargs: Any) -> None:
            started.append(
                SimpleNamespace(
                    name=name, query=dict(query), principal=kwargs.get("principal"), userinfo=kwargs.get("userinfo")
                )
            )
            if name in denied:
                raise QueryAccessDenied()
            await queue.put({name: pd.DataFrame({"value": [1]})})

        if not real_path:
            monkeypatch.setattr(LocalExecutor, "execute", execute)
        else:
            class _FakeConnection:
                async def __aenter__(self) -> "_FakeConnection":
                    return self

                async def __aexit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
                    return None

                async def query(self, _statement: str) -> tuple[None, None]:
                    return None, None

            class _FakeDatabase:
                async def connection(self) -> _FakeConnection:
                    return _FakeConnection()

            def fake_default_connection(self: Any, driver: str = "pg", dsn: str | None = None, params: dict | None = None) -> _FakeDatabase:
                db_calls.append((driver, dsn, params))
                return _FakeDatabase()

            monkeypatch.setattr(
                "querysource.interfaces.connections.Connection.default_connection",
                fake_default_connection,
            )

        built: list = []

        class SpyMultiQS(MultiQS):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                built.append(kwargs)
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(handler_module, "MultiQS", SpyMultiQS)
        output = MagicMock()
        output.return_value.response = AsyncMock(return_value=web.Response(status=200))
        monkeypatch.setattr(handler_module, "DataOutput", output)
        transform = MagicMock()
        monkeypatch.setattr("querysource.queries.multi.get_transform_module", transform)
        destination = MagicMock()
        destination.return_value.return_value.run = AsyncMock(return_value=pd.DataFrame({"value": [1]}))
        monkeypatch.setattr("querysource.outputs.destinations.get_destination", destination)

        client = TestClient(TestServer(app))
        await client.start_server()
        clients.append(client)
        return SimpleNamespace(
            client=client,
            started=started,
            db_calls=db_calls,
            built=built,
            output=output,
            transform=transform,
            destination=destination,
            audit=audit,
            headers={"X-API-KEY": token_urlsafe()},
        )

    yield build
    for client in clients:
        await client.close()


async def _call(run: SimpleNamespace, method: str = "GET", path: str = _PATH, **kwargs: Any) -> int:
    """Call a stored route with the key and return the status."""
    response = await run.client.request(method, path, headers=run.headers, **kwargs)
    return response.status


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [_PATH, _V3])
async def test_key_without_grant_is_denied_for_a_superuser_owner(keyed: Callable, path: str) -> None:
    """The shipped deny outranks the owner's full access: nothing starts."""
    run = await keyed(groups=("superuser",))
    assert await _call(run, path=path) == 404
    assert run.started == []
    assert run.audit.await_args.args[1] == "ERROR"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("path", [_PATH, _V3, _V3 + ":csv"])
@pytest.mark.parametrize("slug", ["report", "*"])
async def test_granted_key_runs_stored_multi(keyed: Callable, method: str, path: str, slug: str) -> None:
    """A device-pinned grant runs every child as the owner principal."""
    run = await keyed(_grant("slug:multi_execute", slug=slug))
    assert await _call(run, method, path) == 200
    if path.startswith(_V3):
        run.audit.assert_awaited_once()
        assert "querysource.operation=multi" in run.audit.await_args.args[0].response
    assert sorted(child.name for child in run.started) == ["a", "b"]
    assert {child.principal.user_id for child in run.started} == {"7"}
    # Row rules need the verified claims the principal does not carry.
    assert {child.userinfo["username"] for child in run.started} == {"reader"}
    kwargs = run.built[0]
    assert kwargs["principal"].user_id == "7"
    assert kwargs["query"] is None
    assert kwargs["authorize"] is not None
    run.output.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "selector, status",
    [
        ({"user_id": 7, "device_id": "0b6f2c1e-0000-4000-8000-000000000002"}, 404),
        ({"user_id": 8, "device_id": _DEVICE}, 404),
        ({"user_id": 7}, 403),
    ],
)
async def test_wildcard_requires_matching_key_pair(keyed: Callable, selector: dict, status: int) -> None:
    """A different device, different owner or owner-only selector cannot start children."""
    grant = _grant("slug:multi_execute", slug="*", subjects={"auth_methods": ["apikey"], "api_keys": [selector]})
    run = await keyed(grant)
    assert await _call(run, path=_V3) == status
    assert run.started == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "member,device,status",
    [(True, _DEVICE, 200), (False, _DEVICE, 404), (True, "0b6f2c1e-0000-4000-8000-000000000002", 404)],
)
async def test_v3_powerbi_key_requires_group_network_and_device(
    keyed: Callable, member: bool, device: str, status: int
) -> None:
    """The example restricts even owners with a general grant on the parent."""
    path = "/api/v3/queries/sales_report"
    run = await keyed(
        powerbi=True,
        device=device,
        owner=("sales_report", *_CHILDREN),
        groups=("readers", "powerbi_users") if member else ("readers",),
    )
    run.headers["X-Forwarded-For"] = "192.0.2.15"
    assert await _call(run, path=path) == status
    assert len(run.started) == (2 if status == 200 else 0)
    run.started.clear()
    run.headers["X-Forwarded-For"] = "203.0.113.8"
    assert await _call(run, "POST", path) == 404
    assert run.started == []


@pytest.mark.asyncio
async def test_v3_powerbi_wildcard_respects_network(keyed: Callable) -> None:
    """The wildcard covers a second device only on the configured Power BI network."""
    device = "0b6f2c1e-0000-4000-8000-000000000002"
    grant = _grant(
        "slug:multi_execute",
        slug="*",
        subjects={
            "auth_methods": ["apikey"],
            "groups": ["powerbi_users"],
            "api_keys": [{"user_id": 7, "device_id": _DEVICE}, {"user_id": 7, "device_id": device}],
        },
        conditions={"environment": {"source_networks": ["powerbi"]}},
    )
    run = await keyed(grant, powerbi_network_only=True, device=device, groups=("readers", "powerbi_users"))
    run.headers["X-Forwarded-For"] = "192.0.2.15"
    assert await _call(run, path=_V3) == 200
    run.started.clear()
    run.headers["X-Forwarded-For"] = "203.0.113.8"
    assert await _call(run, path=_V3) == 404
    assert run.started == []


@pytest.mark.asyncio
async def test_wildcard_execute_respects_parent_deny(keyed: Callable) -> None:
    """A higher-priority exception can still block one stored pipeline."""
    deny = _grant("slug:multi_execute", name="deny_report", effect="deny", priority=700)
    run = await keyed(_grant("slug:multi_execute", slug="*"), deny)
    assert await _call(run, path=_V3) == 404
    assert run.started == []


@pytest.mark.asyncio
async def test_v3_key_restrictions(keyed: Callable) -> None:
    """A key cannot replace the pipeline, change the route or execute without PBAC."""
    run = await keyed(_grant("slug:multi_execute"))
    assert await _call(run, "POST", _V3, json=_PIPELINE) == 400
    assert await _call(run, path=_V3 + "/extra") == 400
    assert await _call(run, path=_V3 + ":csv:json") == 400
    assert run.started == []
    run = await keyed(_grant("slug:multi_execute"), pbac=False)
    assert await _call(run, path=_V3) == 403
    assert run.started == []


@pytest.mark.asyncio
async def test_keyed_body_filters_only_its_child(keyed: Callable) -> None:
    """Conditions reach the named child; format options are not conditions."""
    run = await keyed(_grant("slug:multi_execute"))
    body = {"a": {"store": "x"}, "_output_options": {}, "_csv_options": {}, "_graph_options": {}, "no_return": False}
    assert await _call(run, "POST", json=body) == 200
    queries = {child.name: child.query for child in run.started}
    assert queries["a"] == {"slug": "child_a", "store": "x"}
    assert queries["b"] == {"slug": "child_b"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"queries": {}},
        {"files": {}},
        {"sources": []},
        {"Output": []},
        {"unknown": {}},
        {"_report_options": {}},
        {"a": "text"},
        {"a": {"slug": "other"}},
        {"a": {"tenant": None}},
        {"a": {"pre-hook": "DELETE FROM t"}},
    ],
    ids=["queries", "files", "sources", "output", "unknown", "report", "scalar", "slug", "tenant", "hook"],
)
async def test_body_key_outside_children_is_400(keyed: Callable, body: dict) -> None:
    """The body cannot redefine, route or extend the pipeline."""
    run = await keyed(_grant("slug:multi_execute"))
    assert await _call(run, "POST", json=body) == 400
    assert run.started == []


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["{", "[]", "null", "1", '"a"', '{"a": []}', '{"nope": {}}'])
async def test_invalid_body_precedes_owner_preflight(keyed: Callable, raw: str) -> None:
    """A bad body answers 400 even when the owner lacks a child."""
    run = await keyed(_grant("slug:multi_execute"), owner=("report",))
    assert await _call(run, "POST", data=raw) == 400
    assert run.started == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action, step",
    [("slug:multi_write", "Table"), ("slug:multi_export", "ToS3")],
)
async def test_secondary_capability_requires_device_pin(keyed: Callable, action: str, step: str) -> None:
    """A broad allow does not stand in for a device grant on a risky step."""
    broad = _grant(action, subjects={"groups": ["readers"]})
    pipeline = {**_PIPELINE, "Output": [{step: {}}]}
    run = await keyed(_grant("slug:multi_execute"), broad, pipeline=pipeline)
    assert await _call(run) == 403
    assert run.started == []
    run.destination.assert_not_called()

    run = await keyed(_grant("slug:multi_execute"), _grant(action), pipeline=pipeline)
    assert await _call(run) == 200
    run.destination.assert_called_once_with(step)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "child, action",
    [
        ({"query": "SELECT 1", "driver": "pg"}, "slug:multi_raw"),
        ({"slug": "child_b", "remote": True}, "slug:multi_remote"),
    ],
    ids=["raw", "remote"],
)
async def test_keyed_raw_and_remote_are_refused(keyed: Callable, child: dict, action: str) -> None:
    """Reserved children answer 403 before any child starts, even when granted."""
    pipeline = {"queries": {"a": {"slug": "child_a"}, "b": child}}
    run = await keyed(_grant("slug:multi_execute"), _grant(action), pipeline=pipeline)
    assert await _call(run) == 403
    assert run.started == []


@pytest.mark.asyncio
async def test_keyed_child_denial_returns_404(keyed: Callable) -> None:
    """A denial raised inside a child thread stops the run before transforms and outputs."""
    pipeline = {**_PIPELINE, "Transform": [{"tOrder": {}}], "Output": [{"Table": {}}]}
    run = await keyed(_grant("slug:multi_execute"), _grant("slug:multi_write"), pipeline=pipeline, denied=("b",))
    assert await _call(run) == 404
    assert "b" in [child.name for child in run.started]
    run.transform.assert_not_called()
    run.destination.assert_not_called()
    run.output.assert_not_called()


@pytest.mark.asyncio
async def test_keyed_row_filter_denial_is_404(keyed: Callable) -> None:
    """A real QueryObject row-filter denial is hidden from a keyed caller."""
    pipeline = {**_PIPELINE, "Transform": [{"tOrder": {}}], "Output": [{"Table": {}}]}
    run = await keyed(
        _grant("slug:multi_execute"),
        _grant("slug:multi_write"),
        pipeline=pipeline,
        real_path=True,
    )

    assert await _call(run) == 404
    assert run.db_calls
    run.transform.assert_not_called()
    run.destination.assert_not_called()
    run.output.assert_not_called()


@pytest.mark.asyncio
async def test_keyed_semantic_field_denial_is_404(keyed: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    """A semantic field denial inside a real child is hidden from a keyed caller."""
    prepare = AsyncMock(side_effect=SemanticFieldDenied("revenue"))
    monkeypatch.setattr(dbProvider, "prepare_connection", prepare)
    pipeline = {**_PIPELINE, "Transform": [{"tOrder": {}}], "Output": [{"Table": {}}]}
    run = await keyed(
        _grant("slug:multi_execute"),
        _grant("slug:multi_write"),
        pipeline=pipeline,
        real_path=True,
    )

    assert await _call(run) == 404
    prepare.assert_awaited()


@pytest.mark.asyncio
async def test_session_semantic_field_denial_is_403(keyed: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    """A session caller keeps the 403 of a semantic field denial."""
    monkeypatch.setattr(dbProvider, "prepare_connection", AsyncMock(side_effect=SemanticFieldDenied("revenue")))
    run = await keyed(real_path=True)

    response = await run.client.post(_PATH, json={"a": {}})

    assert response.status == 403


@pytest.mark.asyncio
async def test_session_row_filter_denial_is_403(keyed: Callable) -> None:
    """A real QueryObject row-filter denial keeps 403 for a session caller."""
    run = await keyed(real_path=True)

    response = await run.client.post(_PATH, json={"a": {}})

    assert response.status == 403
    assert run.db_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [_PATH, _V3])
async def test_key_specific_deny_on_child_applies(keyed: Callable, path: str) -> None:
    """A deny on API keys for one child beats the owner's permission."""
    deny = _grant(
        "slug:execute",
        slug="child_b",
        name="no_keys_on_child",
        effect="deny",
        subjects={"auth_methods": ["apikey"]},
        priority=700,
    )
    run = await keyed(_grant("slug:multi_execute"), deny)
    assert await _call(run, path=path) == 404
    assert run.started == []


@pytest.mark.asyncio
@pytest.mark.parametrize("slug", ["report", "*"])
async def test_owner_ceiling_applies(keyed: Callable, slug: str) -> None:
    """A key grant never exceeds what its owner may execute."""
    run = await keyed(_grant("slug:multi_execute", slug=slug), owner=("report", "child_a"))
    assert await _call(run) == 404
    assert run.started == []


@pytest.mark.asyncio
async def test_owner_principal_denial_returns_404(keyed: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    """A QueryAccessDenied from the owner preflight reaches the key as 404."""
    run = await keyed(_grant("slug:multi_execute"))
    monkeypatch.setattr(MultiQS, "_preflight_principal", AsyncMock(side_effect=QueryAccessDenied()))
    assert await _call(run) == 404
    assert run.started == []


@pytest.mark.asyncio
async def test_session_caller_skips_key_decision(keyed: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    """A session run has no key decision, validator or keyed status mapping."""
    decide = AsyncMock()
    monkeypatch.setattr(QueryHandler, "_authorize_key", decide)
    run = await keyed()
    body = {"a": {"store": "x"}}
    response = await run.client.post(_PATH, json=body)
    assert response.status == 200
    decide.assert_not_awaited()
    # Children run as the session user; MultiQS itself gets no principal.
    assert {child.principal.user_id for child in run.started} == {"7"}
    kwargs = run.built[0]
    assert kwargs["principal"] is None
    assert kwargs["keyed_body_validator"] is None
    assert kwargs["query"] is not None

    # Without the key, QueryAccessDenied keeps the generic query error it had before.
    monkeypatch.setattr(MultiQS, "query", AsyncMock(side_effect=QueryAccessDenied()))
    assert (await run.client.get(_PATH)).status == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("pbac", [True, False])
async def test_handler_passes_credential_context(keyed: Callable, pbac: bool) -> None:
    """MultiQS gets the app and session that pick database credentials, with or without PBAC."""
    run = await keyed(pbac=pbac)
    app = run.client.server.app
    assert (app.get("security") is not None) is pbac

    assert (await run.client.get(_PATH)).status == 200

    context_app, context_session = run.built[0]["credential_context"]
    assert context_app is app
    assert context_session is run.built[0]["user_session"]
    assert context_session[conf.AUTH_SESSION_OBJECT]["user_id"] == 7
    assert {child.principal.user_id for child in run.started} == {"7"}


@pytest.mark.asyncio
async def test_usage_event_has_capabilities_and_device(keyed: Callable) -> None:
    """Keyed audit events expose checked capabilities and device, never the key value."""
    run = await keyed(_grant("slug:multi_execute"))
    assert await _call(run) == 200
    keyed_record = run.audit.await_args.args[0].response
    assert "querysource.capabilities=multi_execute" in keyed_record
    assert f"querysource.api_key.device={_DEVICE}" in keyed_record
    assert run.headers["X-API-KEY"] not in keyed_record

    session = await keyed()
    assert (await session.client.get(_PATH)).status == 200
    session_record = session.audit.await_args.args[0].response
    assert "querysource.capabilities=" not in session_record
    assert "querysource.api_key.device=" not in session_record


@pytest.mark.asyncio
@pytest.mark.parametrize("resource, action", [("datasource", "datasource:use"), ("driver", "driver:use")])
async def test_key_specific_deny_on_child_datasource_or_driver(keyed: Callable, resource: str, action: str) -> None:
    """A key deny on the children's datasource or driver starts nothing; sessions are unaffected."""
    deny = _grant(
        action,
        name=f"no_keys_on_{resource}",
        effect="deny",
        resources=[f"{resource}:*"],
        subjects={"auth_methods": ["apikey"]},
        priority=700,
    )
    run = await keyed(_grant("slug:multi_execute"), deny)
    assert await _call(run) == 404
    assert run.started == []
    assert (await run.client.get(_PATH)).status == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("resource, action", [("datasource", "datasource:use"), ("driver", "driver:use")])
async def test_session_child_source_deny_starts_nothing(keyed: Callable, resource: str, action: str) -> None:
    """Session callers also need source grants before any stored child starts."""
    deny = _grant(
        action,
        name=f"no_session_{resource}",
        effect="deny",
        resources=[f"{resource}:*"],
        subjects={"groups": ["readers"]},
        priority=700,
    )
    run = await keyed(_grant("slug:multi_execute"), deny)

    assert (await run.client.get(_PATH)).status == 404
    assert run.started == []


@pytest.mark.asyncio
async def test_cookie_of_another_user_does_not_replace_the_key_owner(
    keyed: Callable, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the real session stack, a keyed request ignores a cookie session sent with it."""
    store: dict[str, str] = {}

    class MemoryRedis:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def get(self, key: str) -> str | None:
            return store.get(key)

    monkeypatch.setattr("navigator_session.storages.redis.aioredis.Redis", MemoryRedis)
    storage = RedisStorage()
    storage._use_cookies = True
    other = {"user_id": 99, "username": "other", "groups": ["superuser"], "roles": []}
    store["session:s99"] = storage._encoder({SESSION_KEY: "99", conf.AUTH_SESSION_OBJECT: other})
    store["user:99"] = "s99"
    cookie = f"{storage.__name__}={storage._encoder({'session_id': 's99'})}"

    probe = make_mocked_request("GET", _PATH, headers={"Cookie": cookie})
    probe[SESSION_STORAGE] = storage
    loaded = await real_get_session(probe, new=False, ignore_cookie=False)
    assert loaded[conf.AUTH_SESSION_OBJECT]["user_id"] == 99, "the cookie session must be real"

    run = await keyed(_grant("slug:multi_execute"), outer=(session_middleware(None, storage),))
    monkeypatch.setattr("navigator_auth.abac.guardian.get_session", real_get_session)
    seen: list = []
    get_user = Guardian.get_user

    async def spy(self: Guardian, request: web.Request) -> tuple:
        session, user = await get_user(self, request)
        seen.append(session[conf.AUTH_SESSION_OBJECT]["user_id"])
        return session, user

    monkeypatch.setattr(Guardian, "get_user", spy)
    run.headers["Cookie"] = cookie
    assert await _call(run) == 200
    assert seen and set(seen) == {7}
    assert {child.principal.user_id for child in run.started} == {"7"}


@pytest.mark.asyncio
async def test_policy_reload_keeps_keys_working_and_drops_removed_grants(keyed: Callable, tmp_path: Path) -> None:
    """A reload reads each policy once: grants keep working and removed ones stop."""
    run = await keyed(_grant("slug:multi_execute"))
    pdp = run.client.server.app["abac"]

    def snapshot() -> dict:
        return {
            p.name: (
                p.effect,
                p.priority,
                p.enforcing,
                sorted(p._actions),
                str(p._subjects.api_keys),
                str(p._subjects.auth_methods),
                sorted(r.pattern for r in p._resource_patterns),
            )
            for p in pdp.evaluator._index.all()
        }

    booted = snapshot()
    for _ in range(2):
        await pdp.reload_policies()
    assert len(pdp.evaluator._index.all()) == len(booted)
    assert snapshot() == booted
    assert await _call(run) == 200

    policies = (tmp_path / "zz_test.yaml").read_text()
    (tmp_path / "zz_test.yaml").write_text(policies.replace(_grant("slug:multi_execute"), ""))
    await pdp.reload_policies()
    run.started.clear()
    assert await _call(run) == 404
    assert run.started == []


@pytest.mark.asyncio
@pytest.mark.parametrize("child_id, expected", [(123, 200), (456, 404)])
async def test_key_program_scope_checks_children(keyed: Callable, child_id: int, expected: int) -> None:
    """Check all resolved children before any dispatch, including the owner ceiling."""
    from navigator_auth.abac.policies.evaluator import PolicyEvaluator

    if not hasattr(PolicyEvaluator, "condition_keys"):
        pytest.skip("requires navigator-auth with YAML query conditions")
    allowed = _grant(
        "slug:execute", slug="*", subjects={"groups": ["readers"]},
        conditions={"query_program_id": [123, 1]}, priority=301,
    )
    denied = _grant(
        "slug:execute", slug="*", subjects={"groups": ["readers"]}, name="other_programs",
        effect="deny", priority=300,
    )
    run = await keyed(
        _grant(
            "slug:multi_execute",
            conditions={"query_tenant": "public", "environment": {"source_networks": ["powerbi"]}},
        ),
        allowed, denied, program_ids={"report": 123, "child_b": child_id},
        powerbi_network_only=True,
    )
    run.headers["X-Forwarded-For"] = "203.0.113.8"
    assert await _call(run, path=_V3) == 404
    assert not run.started
    run.headers["X-Forwarded-For"] = "192.0.2.15"
    assert await _call(run, path=_V3) == expected
    assert len(run.started) == (2 if expected == 200 else 0)
