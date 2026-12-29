"""Tests for propagating a library caller principal to child queries."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pandas as pd
import pytest

import querysource.auth.enforcement as enforcement
from querysource.auth.principal import QSPrincipal
from querysource.auth.user_filter import AUTH_SESSION_OBJECT
from querysource.exceptions import UserFilterDenied
from querysource.models import QueryModel
from querysource.providers.semantic import semanticProvider
from querysource.providers.sql import sqlProvider
from querysource.queries.multi import MultiQS
from querysource.queries.multi.sources.executors import LocalExecutor
from querysource.queries.multi.sources.query import ThreadQuery
from querysource.queries.obj import QueryObject
from querysource.tenants import LoadedDefinition, QueryIdentity, QueryStore


@pytest.mark.asyncio
async def test_local_executor_forwards_principal(monkeypatch):
    """LocalExecutor passes the principal into the child QueryObject."""
    principal = QSPrincipal(user_id="user-1")
    recorded = {}

    class RecorderQueryObject:
        def __init__(self, *args, **kwargs):
            recorded.update(kwargs)

        async def build_provider(self):
            return self

        async def query(self):
            return None

    monkeypatch.setattr(
        "querysource.queries.multi.sources.executors.QueryObject", RecorderQueryObject
    )

    await LocalExecutor().execute(
        "child",
        {"slug": "orders"},
        asyncio.Queue(),
        None,
        principal=principal,
    )

    assert recorded["principal"] is principal


@pytest.mark.asyncio
async def test_query_object_passes_principal_to_provider(monkeypatch):
    """QueryObject includes its principal in slug provider construction args."""
    principal = QSPrincipal(user_id="user-1")
    provider_kwargs = {}

    class RecorderProvider:
        def __init__(self, **kwargs):
            provider_kwargs.update(kwargs)

        async def prepare_connection(self):
            return None

    runtime = SimpleNamespace(is_cached=False, cache_timeout=3600, conditions={})
    loaded_definition = SimpleNamespace(
        identity=SimpleNamespace(slug="orders"), revision="rev-1", runtime=runtime
    )
    query_object = QueryObject(
        "child", {"slug": "orders"}, definition=loaded_definition, principal=principal
    )

    async def fake_get_provider(*args, **kwargs):
        return None, RecorderProvider

    monkeypatch.setattr(query_object, "get_provider", fake_get_provider)
    await query_object.build_provider()

    assert provider_kwargs["principal"] is principal


@pytest.mark.asyncio
async def test_thread_query_forwards_principal():
    """ThreadQuery passes its principal to the configured executor."""
    principal = QSPrincipal(user_id="user-1")
    query = ThreadQuery(
        "child", {"slug": "orders"}, None, asyncio.Queue(), principal=principal
    )
    query._executor = AsyncMock()

    await query.fetch()

    call_kwargs = query._executor.execute.await_args.kwargs
    assert call_kwargs["principal"] is principal


@pytest.mark.asyncio
async def test_child_userinfo_reaches_the_provider(monkeypatch):
    """The caller's claims travel from ThreadQuery to the provider arguments."""
    principal = QSPrincipal(user_id="user-1")
    claims = {"associate_id": "A-1"}
    provider_kwargs = {}

    class RecorderProvider:
        def __init__(self, **kwargs):
            provider_kwargs.update(kwargs)

        async def prepare_connection(self):
            return None

    async def fake_get_provider(self, *args, **kwargs):
        return None, RecorderProvider

    async def fake_query(self):
        return None

    monkeypatch.setattr(QueryObject, "get_provider", fake_get_provider)
    monkeypatch.setattr(QueryObject, "query", fake_query)
    runtime = SimpleNamespace(is_cached=False, cache_timeout=3600, conditions={})
    definition = SimpleNamespace(identity=SimpleNamespace(slug="orders"), revision="rev-1", runtime=runtime)
    query = ThreadQuery(
        "child",
        {"slug": "orders"},
        None,
        asyncio.Queue(),
        definition=definition,
        principal=principal,
        userinfo=claims,
    )

    await query.fetch()

    assert provider_kwargs["userinfo"] == claims


# End-to-end: MultiQS -> ThreadQuery -> QueryObject -> real SQL provider and parser.

_OPTIONS = {"rules": [{"column": "associate_id", "attribute": "associate_id"}]}


def _session(user_id: str, **claims) -> dict:
    """Build a navigator-auth style session."""
    return {AUTH_SESSION_OBJECT: {"user_id": user_id, **claims}}


def _filtered_definition(slug: str = "orders.by_user") -> LoadedDefinition:
    """Build a ``user_filtering`` definition."""
    store = QueryStore(
        database_namespace="localhost:5432/querysource",
        schema="public",
        table="queries",
        has_program_slug=False,
        columns=frozenset({"query_slug"}),
    )
    runtime = QueryModel(
        query_slug=slug,
        program_slug="restricted",
        provider="db",
        query_raw="SELECT * FROM orders {where_cond}",
        user_filtering=True,
        user_filter_options=_OPTIONS,
    )
    return LoadedDefinition(identity=QueryIdentity(store=store, slug=slug), runtime=runtime, revision="rev1")


@pytest.fixture
def rendered(monkeypatch):
    """Run children against the real SQL parser; record the SQL and credentials of each run."""
    records: list[dict] = []

    async def get_provider(self, entry, session=None, app=None):
        self._seen_credentials = (app, session)
        return "connection", sqlProvider

    async def query(self):
        records.append({"sql": self._qs._query, "credentials": self._seen_credentials})
        await self._queue.put({self._name: pd.DataFrame({"a": [1]})})

    monkeypatch.setattr(QueryObject, "get_provider", get_provider)
    monkeypatch.setattr(QueryObject, "query", query)
    return records


@pytest.fixture
def no_enforce(monkeypatch):
    """Fail the test when ``enforce_principal`` is called."""
    mock = AsyncMock(side_effect=AssertionError("session runs must not call enforce_principal"))
    monkeypatch.setattr(enforcement, "enforce_principal", mock)
    return mock


@pytest.fixture
def allow_enforce(monkeypatch):
    """Allow every principal pre-flight check."""
    mock = AsyncMock(return_value=enforcement.AccessDecision(allowed=True, pbac_enabled=True))
    monkeypatch.setattr(enforcement, "enforce_principal", mock)
    return mock


def _multiqs(**kwargs) -> MultiQS:
    """Build a one-child MultiQS whose definition repository is in memory."""
    loaded = _filtered_definition()
    mqs = MultiQS(queries={"child": {"slug": loaded.identity.slug}}, **kwargs)
    repo = SimpleNamespace(
        registry=SimpleNamespace(resolve=lambda tenant: loaded.identity.store),
        get=AsyncMock(return_value=loaded),
    )
    mqs.get_definition_repository = AsyncMock(return_value=repo)
    return mqs


@pytest.mark.asyncio
async def test_session_child_rows_are_filtered(rendered, no_enforce) -> None:
    """A custom claim becomes a predicate in the SQL rendered by the real parser."""
    await _multiqs(user_session=_session("7", associate_id="A-7")).query()

    assert "associate_id" in rendered[0]["sql"]
    assert "'A-7'" in rendered[0]["sql"]
    no_enforce.assert_not_awaited()


@pytest.mark.asyncio
async def test_superuser_session_child_is_not_filtered(rendered, no_enforce) -> None:
    """The superuser bypass of the single-query route applies to children."""
    await _multiqs(user_session=_session("1", superuser=True)).query()

    assert "associate_id" not in rendered[0]["sql"]


@pytest.mark.asyncio
async def test_missing_claim_denies_a_keyed_child(rendered, allow_enforce) -> None:
    """A keyed child whose caller lacks the claim is denied, not left unfiltered."""
    mqs = _multiqs(
        principal=QSPrincipal(user_id="7"),
        user_session=_session("7"),
        keyed_body_validator=lambda children: None,
    )

    with pytest.raises(UserFilterDenied):
        await mqs.query()

    assert rendered == []


@pytest.mark.asyncio
async def test_claims_of_another_user_are_not_used(rendered, allow_enforce) -> None:
    """Claims whose ``user_id`` differs from the principal's never fill a rule."""
    mqs = _multiqs(principal=QSPrincipal(user_id="7"), user_session=_session("8", associate_id="A-8"))

    with pytest.raises(UserFilterDenied):
        await mqs.query()

    assert rendered == []


@pytest.mark.parametrize(
    "principal, expected",
    [
        (QSPrincipal(user_id="7"), {"user_id": 7, "associate_id": "A-7"}),
        (QSPrincipal(user_id="8"), {}),
        (QSPrincipal.for_authz("backend"), {}),
        (None, {}),
    ],
)
def test_child_claims(principal, expected) -> None:
    """Claims follow only the principal they describe."""
    mqs = MultiQS(queries={"child": {"slug": "s"}}, user_session=_session(7, associate_id="A-7"))

    assert mqs._child_claims(principal) == expected


@pytest.mark.asyncio
async def test_two_callers_are_isolated(rendered, no_enforce) -> None:
    """Two concurrent MultiQS runs: each child sees its own claims and credential context."""
    sessions = [_session("7", associate_id="A-7"), _session("8", associate_id="B-8")]
    apps = [{"name": "one"}, {"name": "two"}]

    await asyncio.gather(*(
        _multiqs(user_session=session, credential_context=(app, session)).query()
        for app, session in zip(apps, sessions, strict=True)
    ))

    assert len(rendered) == 2
    for app, session, claim, other in zip(apps, sessions, ("A-7", "B-8"), ("B-8", "A-7"), strict=True):
        record = next(item for item in rendered if claim in item["sql"])
        assert other not in record["sql"]
        assert record["credentials"][0] is app
        assert record["credentials"][1] is session


@pytest.mark.asyncio
@pytest.mark.parametrize("has_context", [True, False])
async def test_semantic_child_resolves_its_datasource_with_the_context(monkeypatch, has_context) -> None:
    """The context reaches the semantic provider, which resolves its own datasource."""
    seen = {}

    class Manager:
        def __init__(self, **kwargs):
            pass

        async def datasource(self, name, session=None, app=None):
            seen["datasource"] = (app, session)
            return SimpleNamespace(driver="pg"), "connection"

        def credential_scope(self, name, session=None, app=None):
            seen["scope"] = (app, session)
            return None

    monkeypatch.setattr("querysource.providers.semantic.QueryConnection", Manager)
    app, session = {}, _session("7")
    provider = semanticProvider.__new__(semanticProvider)
    provider.resource = SimpleNamespace(connection="warehouse")
    provider._request = None
    provider._loop = None
    provider._credential_context = (app, session) if has_context else None

    await provider._resolve_datasource()

    expected = (app, session) if has_context else (None, None)
    assert seen["datasource"] == expected
    assert seen["scope"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("accepts", [True, False])
async def test_context_is_passed_only_to_providers_that_accept_it(monkeypatch, accepts) -> None:
    """Other providers never receive the new keyword."""
    provider_kwargs = {}

    class RecorderProvider:
        accepts_credential_context = accepts

        def __init__(self, **kwargs):
            provider_kwargs.update(kwargs)

        async def prepare_connection(self):
            return None

    async def get_provider(self, entry, session=None, app=None):
        return None, RecorderProvider

    monkeypatch.setattr(QueryObject, "get_provider", get_provider)
    context = ({}, _session("7"))
    query_object = QueryObject(
        "child", {"slug": "orders.by_user"}, definition=_filtered_definition(), credential_context=context
    )

    await query_object.build_provider()

    assert provider_kwargs.get("credential_context") == (context if accepts else None)
    assert semanticProvider.accepts_credential_context is True
