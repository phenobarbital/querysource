"""End-to-end query scope policies with the real router and policy engine."""

from collections.abc import AsyncIterator
from pathlib import Path
from shutil import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from aiohttp import ClientTimeout, web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
from navigator_auth.conf import AUTH_SESSION_OBJECT

from querysource.auth.principal import QSPrincipal
from querysource.exceptions import QueryAccessDenied
from querysource.handlers.service import QueryService
from querysource.queries.qs import QS
from querysource.repositories import DefinitionRepository
from querysource.services import QuerySource
from querysource.tenants import QueryStore, TenantRegistry

pytestmark = pytest.mark.skipif(
    not hasattr(PolicyEvaluator, "condition_keys"), reason="requires navigator-auth with YAML query conditions"
)
_ROOT = Path(__file__).resolve().parents[2]


@pytest_asyncio.fixture
async def scoped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    """Start real HTTP handlers and replace the DB, session and output boundaries."""
    copy(_ROOT / "docs/pokemon_query_scope.yaml", tmp_path)
    copy(_ROOT / "policies/baseline.yaml", tmp_path)
    monkeypatch.setattr("querysource.services.QS_POLICY_PATH", str(tmp_path))
    monkeypatch.setattr("querysource.services.QS_PBAC_ENABLED", True)
    monkeypatch.setattr("querysource.template.parser.BASE_DIR", tmp_path)
    (tmp_path / "templates").mkdir()
    monkeypatch.setattr("querysource.auth.pbac._RUNTIME", None)
    app = web.Application()
    QuerySource(lazy=True).setup(app)
    app.on_startup.clear()
    app.on_shutdown.clear()
    registry = TenantRegistry()
    registry._stores = tuple(
        QueryStore("test", schema, "queries", schema == "public", frozenset({"program_id"}))
        for schema in ("public", "pokemon", "other")
    )
    registry._default_store = registry._stores[0]
    app["qs_tenant_registry"] = registry
    rows = {
        "foreign": (456, "other"),
        "shared": (1, "default"),
        "report": (123, "pokemon"),
        "private_default": (1, "other"),
    }

    async def fetch_one(statement: str, slug: str) -> dict:
        """Return persisted columns in the physical shape of the selected store."""
        program_id, program_slug = rows[slug]
        row = dict(query_slug=slug, program_id=program_id, provider="db", query_raw="SELECT 1")
        if '"public"' in statement:
            row["program_slug"] = program_slug
        return row

    conn = MagicMock()
    conn.__aenter__.return_value = conn
    conn.fetch_one = AsyncMock(side_effect=fetch_one)
    conn.fetch_all = AsyncMock(return_value=[
        dict(query_slug=name, program_id=i, program_slug=s, query_raw="SELECT 1") for name, (i, s) in rows.items()
    ])
    conn.fetchval = AsyncMock(return_value=len(rows))
    factory = AsyncMock(return_value=conn)
    app["qs_connection"] = SimpleNamespace(acquire=factory)
    repo = DefinitionRepository(registry, factory)
    repo.get = AsyncMock(wraps=repo.get)
    app["qs_definition_repository"] = repo
    claims = dict(user_id=7, username="demo", groups=["pokemon_users"], programs=["pokemon"], query_program_id=123)
    session = {AUTH_SESSION_OBJECT: claims}
    monkeypatch.setattr("querysource.handlers.abstract.get_session", AsyncMock(return_value=session))
    query = SimpleNamespace(accepts=lambda: None, build_provider=AsyncMock(), _qs=SimpleNamespace(_definition=None))
    source = AsyncMock(return_value=query)
    monkeypatch.setattr(QueryService, "get_source", source)
    output = MagicMock()
    output.return_value.response = AsyncMock(side_effect=lambda *args, **kwargs: web.Response(status=200))
    monkeypatch.setattr("querysource.handlers.service.DataOutput", output)
    monkeypatch.setattr(app["abac"]._auditlog, "log", AsyncMock())
    async with TestClient(TestServer(app), timeout=ClientTimeout(total=5)) as client:
        yield SimpleNamespace(client=client, repo=repo, source=source, registry=registry, conn=conn, pdp=app["abac"])


@pytest.mark.asyncio
async def test_same_slug_and_selectors(scoped: SimpleNamespace) -> None:
    """Bind the physical owner, reject spoofed selectors and reuse the checked definition."""
    for tenant, slug, body, status in (
        ("pokemon", "report", {"tenant": "pokemon", "program_slug": "pokemon"}, 200),
        ("other", "report", {}, 404),
        ("other", "shared", {"program_id": 1}, 404),
        ("public", "report", {"program_id": 123}, 200),
        ("public", "report", {"tenant": "pokemon"}, 404),
        ("public", "shared", {"program_id": 1}, 200),
        ("public", "private_default", {}, 404),
        ("public", "foreign", {"program_slug": "pokemon", "program_id": 123}, 404),
        ("pokemon", "report", {"program_slug": "other"}, 404),
        ("pokemon", "report", {"program_id": True}, 404),
        ("pokemon", "report", {}, 200),
    ):
        scoped.repo.get.reset_mock()
        scoped.source.reset_mock()
        response = await scoped.client.post(f"/api/v1/{tenant}/queries/{slug}", json=body)
        assert response.status == status, (tenant, slug, body, await response.text())
        scoped.repo.get.assert_awaited_once()
        if status == 200:
            assert scoped.source.await_args.kwargs["definition"].identity.store.schema == tenant
        else:
            scoped.source.assert_not_awaited()
    duplicate = await scoped.client.get("/api/v1/pokemon/queries/report?tenant=other&tenant=pokemon")
    assert duplicate.status == 404


@pytest.mark.asyncio
async def test_visible_totals(scoped: SimpleNamespace) -> None:
    """Apply the policy before computing pages, counts and optional filters."""
    response = await scoped.client.get("/api/v1/public/queries?page_size=1")
    assert response.status == 200
    assert response.headers["X-Total-Count"] == "2"
    shared = (await response.json())["data"][0]
    assert shared["query_slug"] == "shared"
    assert "query_raw" not in shared
    response = await scoped.client.get("/api/v1/public/queries?program_slug=pokemon")
    assert response.headers["X-Total-Count"] == "1"
    assert (await response.json())["data"][0]["query_slug"] == "report"


@pytest.mark.asyncio
async def test_describe_projection(scoped: SimpleNamespace) -> None:
    """Only return requested fields after filtering by non-projected metadata."""
    scoped.conn.fetch_all.return_value = [
        {key: value for key, value in row.items() if key != "query_raw"}
        for row in scoped.conn.fetch_all.return_value
    ]
    response = await scoped.client.get("/api/v1/queries/describe?fields=query_slug")
    assert response.status == 200
    assert (await response.json())["data"] == [{"query_slug": "shared"}, {"query_slug": "report"}]
    statement = scoped.conn.fetch_all.await_args.args[0]
    assert '"program_id"' in statement and '"program_slug"' in statement


@pytest.mark.asyncio
async def test_library_principal(scoped: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the definition's owner even if the caller's tenant label says otherwise."""
    principal = QSPrincipal(user_id="7", username="demo", groups=("pokemon_users",), tenant_id="pokemon")
    for tenant in ("other", "pokemon"):
        qs = QS(slug="report", tenant=tenant, principal=principal)
        qs.get_definition_repository = AsyncMock(return_value=scoped.repo)
        provider = MagicMock()
        provider.return_value.prepare_connection = AsyncMock()
        monkeypatch.setattr(qs.connection, "get_provider", AsyncMock(return_value=(None, provider)))
        if tenant == "other":
            with pytest.raises(QueryAccessDenied):
                await qs.build_provider()
            qs.connection.get_provider.assert_not_awaited()
        else:
            await qs.build_provider()
            provider.return_value.prepare_connection.assert_awaited_once()


@pytest.mark.asyncio
async def test_describe_detail_uses_the_checked_snapshot(scoped: SimpleNamespace) -> None:
    """Return only permitted definitions and preserve the existing program prefilter."""
    response = await scoped.client.get("/api/v1/queries/report/describe")
    assert response.status == 200
    scoped.repo.get.assert_awaited_once()
    response = await scoped.client.get("/api/v1/queries/foreign/describe")
    assert response.status == 404
    response = await scoped.client.get("/api/v1/pokemon/queries/report/describe?program_slug=other")
    assert response.status == 404


@pytest.mark.asyncio
async def test_live_reload(scoped: SimpleNamespace, tmp_path: Path) -> None:
    """Reload a changed program restriction and keep it when a later reload is malformed."""
    from navigator_auth.abac.policies.resources import CredentialSubjectError

    path = tmp_path / "pokemon_query_scope.yaml"
    url = "/api/v1/pokemon/queries/report"
    assert (await scoped.client.get(url)).status == 200
    contents = path.read_text()
    path.write_text(contents.replace("query_program_id: 123", "query_program_id: 124"))
    await scoped.pdp.reload_policies()
    assert (await scoped.client.get(url)).status == 404
    path.write_text(contents.replace("query_program_id: 123", "query_program_id: true"))
    with pytest.raises(CredentialSubjectError):
        await scoped.pdp.reload_policies()
    assert (await scoped.client.get(url)).status == 404
