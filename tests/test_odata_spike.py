"""Exercise the standalone OData spike using an aiohttp test client."""

import base64
import importlib.util
import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from types import ModuleType
from urllib.parse import urlsplit

import pytest
from aiohttp import BasicAuth
from aiohttp.test_utils import TestClient, TestServer
from lxml import etree

SERVER = Path(__file__).resolve().parents[1] / "scripts" / "odata_spike" / "server.py"
BASE_URL = "https://spike.example.test/odata"
AUTHORIZATION_URI = "https://login.microsoftonline.com/t/oauth2/authorize"
CHALLENGE = f'Bearer authorization_uri="{AUTHORIZATION_URI}"'
KEY = "test-key"


@pytest.fixture
def spike(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the standalone script by path with test settings."""
    monkeypatch.setenv("ODATA_SPIKE_KEY", KEY)
    monkeypatch.setenv("ODATA_SPIKE_BASE_URL", f"{BASE_URL}/")
    monkeypatch.setenv("ODATA_SPIKE_AUTHORIZATION_URI", AUTHORIZATION_URI)
    spec = importlib.util.spec_from_file_location("odata_spike_server", SERVER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
async def client(spike: ModuleType) -> AsyncIterator[TestClient]:
    """Start and close a test server running the spike application."""
    async with TestServer(spike.build_app()) as server:
        async with TestClient(server) as test_client:
            yield test_client


@pytest.mark.parametrize("name", ["ODATA_SPIKE_KEY", "ODATA_SPIKE_BASE_URL", "ODATA_SPIKE_AUTHORIZATION_URI"])
def test_missing_setting_prevents_startup(spike: ModuleType, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Name the missing setting when startup fails."""
    monkeypatch.delenv(name)
    with pytest.raises(RuntimeError, match=name):
        spike.build_app()


async def test_challenge_without_credentials(client: TestClient) -> None:
    """An unauthenticated service-root request gets an authorization URI."""
    response = await client.get("/odata/")
    assert response.status == 401
    assert response.headers["WWW-Authenticate"] == CHALLENGE


@pytest.mark.parametrize("authorization", ["Bearer", "Bearer   "])
async def test_empty_bearer_challenged(client: TestClient, authorization: str) -> None:
    """A bearer scheme with no token gets the same challenge."""
    response = await client.get("/odata/", headers={"Authorization": authorization})
    assert response.status == 401
    assert response.headers["WWW-Authenticate"] == CHALLENGE


@pytest.mark.parametrize("path", ["/odata", "/odata/"])
async def test_basic_key_accepted(client: TestClient, path: str) -> None:
    """The password grants access at either root spelling, including with an empty username."""
    response = await client.get(path, auth=BasicAuth("", KEY))
    assert response.status == 200
    assert response.headers["OData-Version"] == "4.0"
    assert await response.json() == {
        "@odata.context": f"{BASE_URL}/$metadata",
        "value": [{"name": "Events", "kind": "EntitySet", "url": "Events"}],
    }


async def test_wrong_basic_rejected(client: TestClient) -> None:
    """A wrong Basic password returns 401."""
    response = await client.get("/odata/", auth=BasicAuth("spike", "wrong"))
    assert response.status == 401


async def test_metadata_is_csdl(client: TestClient) -> None:
    """The authenticated metadata identifies Events, its key and all four property types."""
    response = await client.get("/odata/$metadata", auth=BasicAuth("spike", KEY))
    assert response.status == 200
    assert response.content_type == "application/xml"
    doc = etree.fromstring(await response.read())
    namespaces = {"edmx": "http://docs.oasis-open.org/odata/ns/edmx", "edm": "http://docs.oasis-open.org/odata/ns/edm"}
    assert doc.tag == f'{{{namespaces["edmx"]}}}Edmx'
    assert doc.get("Version") == "4.0"
    entity_set = doc.find(".//edm:EntitySet[@Name='Events']", namespaces)
    assert entity_set is not None and entity_set.get("EntityType") == "Spike.Event"
    key = doc.find(".//edm:EntityType[@Name='Event']/edm:Key/edm:PropertyRef", namespaces)
    assert key is not None and key.get("Name") == "id"
    amount = doc.find(".//edm:Property[@Name='amount']", namespaces)
    assert amount is not None and amount.get("Scale") == "2"
    assert {node.get("Name"): node.get("Type") for node in doc.findall(".//edm:Property", namespaces)} == {
        "id": "Edm.Int64",
        "created_at": "Edm.DateTimeOffset",
        "created_at_date": "Edm.Date",
        "amount": "Edm.Decimal",
    }


@pytest.mark.parametrize(
    "expression, last_id",
    [
        (None, 12),
        ("created_at_date ge 2026-01-01 and created_at_date lt 2026-01-04", 9),
    ],
)
async def test_two_pages_cover_all_rows(client: TestClient, expression: str | None, last_id: int) -> None:
    """Follow a configured-origin continuation and keep the original filter on later pages."""
    headers = {"Host": "unexpected.example.test", "Authorization": "Bearer opaque"}
    params = {} if expression is None else {"$filter": expression}
    first = await client.get("/odata/Events", headers=headers, params=params)
    assert first.status == 200
    first_page = await first.json()
    assert first_page["@odata.context"] == f"{BASE_URL}/$metadata#Events"
    assert len(first_page["value"]) == 6
    next_link = first_page["@odata.nextLink"]
    assert next_link.startswith(f"{BASE_URL}/Events?")
    local = urlsplit(next_link)
    second = await client.get(f"{local.path}?{local.query}", headers=headers)
    assert second.status == 200
    second_page = await second.json()
    assert "@odata.nextLink" not in second_page
    assert [row["id"] for row in first_page["value"] + second_page["value"]] == list(range(1, last_id + 1))


@pytest.mark.parametrize(
    "expression, ids",
    [
        ("created_at_date ge 2026-01-02 and created_at_date lt 2026-01-03", [4, 5, 6]),
        ("created_at ge 2026-01-02T09:00:00+01:00 and created_at lt 2026-01-03T00:00:00Z", [5, 6]),
        ("id eq 10", [1, 2, 3, 4, 5, 6]),
        ("created_at_date ge 2026-01-02T00:00:00Z and created_at_date lt 2026-01-03", [1, 2, 3, 4, 5, 6]),
    ],
)
async def test_date_filter_applied(client: TestClient, expression: str, ids: list[int]) -> None:
    """Apply supported filters before paging and ignore unsupported expressions."""
    response = await client.get("/odata/Events", params={"$filter": expression}, auth=BasicAuth("spike", KEY))
    assert response.status == 200
    assert [row["id"] for row in (await response.json())["value"]] == ids


async def test_log_has_filter_not_secret(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    """Log paths, decoded OData options and only the permitted unverified claims."""
    caplog.set_level(logging.INFO, logger="odata_spike")
    claims = {
        "aud": "spike-resource",
        "tid": "trial-tenant",
        "scp": "user_impersonation",
        "appid": "trial-client",
        "sub": "private-claim",
    }
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    token = f"header.{payload}.signature"
    expression = "created_at_date ge 2026-01-02 and created_at_date lt 2026-01-03"
    basic = BasicAuth("spike", KEY)
    response = await client.get("/odata/", auth=basic, params={"$unknown": KEY})
    assert response.status == 200
    response = await client.get(
        "/odata/Events",
        headers={"Authorization": f"Bearer {token}"},
        params={"$filter": expression, "$unknown": token, "other": "ignored-option"},
    )
    assert response.status == 200
    assert "/odata/Events" in caplog.text
    assert expression in caplog.text
    for name in ("aud", "tid", "scp", "appid"):
        assert claims[name] in caplog.text
    for secret in (KEY, basic.encode(), token, "private-claim", "ignored-option"):
        assert secret not in caplog.text
