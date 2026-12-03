"""Live end-to-end: per-user automatic filtering (``user_filtering``, FEAT-184).

Real HTTP against a running ``python run.py``. The module seeds a throw-away
schema with rows owned by the logged-in user and by somebody else, registers one
slug per scenario in ``public.queries`` and drops everything at the end.

Requires ``docs/sql/user_filtering.sql`` to be applied; the module skips
otherwise (it never alters the definitions table itself). It needs the login
payload to know the caller's ``user_id``, so it logs in with
``QS_LIVE_USER``/``QS_LIVE_PASSWORD`` (or ``AUTH_TEST_*``) and ignores
``QS_LIVE_TOKEN``.
"""
from __future__ import annotations

import asyncio
import json
import secrets
from dataclasses import dataclass
from typing import Any, AsyncIterator, Iterator

import aiohttp
import pytest

from .conftest import _credentials, _dsn, _login

SLUG_ROUTE = "/api/v2/services/queries/{slug}"
MULTI_ROUTE = "/api/v3/queries"

MISSING_ATTRIBUTE = "qs_live_missing_attr"
FOREIGN_PROGRAM = "qs_live_foreign_program"
OWNER_RULE = {"column": "owner_id", "attribute": "user_id"}


@dataclass(frozen=True)
class Identity:
    """The logged-in caller, as reported by ``POST /api/v1/login``."""

    user_id: int
    superuser: bool
    headers: dict[str, str]

    @property
    def other_user_id(self) -> int:
        return self.user_id + 1_000_000


@dataclass(frozen=True)
class FilterSeed:
    """Names created for this module."""

    schema: str
    prefix: str

    def slug(self, name: str) -> str:
        return f"{self.prefix}_{name}"


def _rows_for(identity: Identity) -> list[tuple[int, int, int]]:
    """``(order_id, owner_id, amount)``: two rows of the caller, two foreign."""
    return [
        (1, identity.user_id, 10),
        (2, identity.other_user_id, 20),
        (3, identity.user_id, 30),
        (4, identity.other_user_id, 40),
    ]


def _scenarios() -> dict[str, dict[str, Any]]:
    """Slug definitions, keyed by scenario name."""
    # ``bypass: []`` keeps the rules active even for a superuser test account.
    strict = {"rules": [OWNER_RULE], "bypass": []}
    return {
        "filtered": {"options": strict},
        "unfiltered": {"options": {}, "enabled": False},
        "missing_attr": {
            "options": {"rules": [{"column": "owner_id", "attribute": MISSING_ATTRIBUTE}], "bypass": []}
        },
        "optional_attr": {
            "options": {
                "rules": [
                    OWNER_RULE,
                    {"column": "amount", "attribute": MISSING_ATTRIBUTE, "required": False},
                ],
                "bypass": [],
            }
        },
        "foreign_program": {
            "options": {**strict, "program": {"restricted": True}},
            "program_slug": FOREIGN_PROGRAM,
        },
        "default_program": {"options": {**strict, "program": {"restricted": True}}},
        "raw": {"options": strict, "is_raw": True},
        "bad_options": {"options": {}},
        "bypass": {"options": {"rules": [OWNER_RULE], "bypass": ["superuser"]}},
    }


async def _missing_columns() -> set[str]:
    from asyncdb import AsyncDB

    db = AsyncDB("pg", dsn=_dsn())
    async with await db.connection() as conn:
        rows, error = await conn.query(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'queries'"
        )
        assert not error, error
    return {"user_filtering", "user_filter_options"} - {row["column_name"] for row in rows}


async def _create(seed: FilterSeed, identity: Identity) -> None:
    from asyncdb import AsyncDB

    db = AsyncDB("pg", dsn=_dsn())
    async with await db.connection() as conn:
        values = ", ".join(f"({o}, {owner}, {amount})" for o, owner, amount in _rows_for(identity))
        for sql in (
            f"CREATE SCHEMA {seed.schema}",
            f"CREATE TABLE {seed.schema}.orders "
            "(order_id integer PRIMARY KEY, owner_id integer NOT NULL, amount integer NOT NULL)",
            f"INSERT INTO {seed.schema}.orders VALUES {values}",
        ):
            _, error = await conn.execute(sql)
            assert not error, f"{sql[:60]}...: {error}"
        for name, scenario in _scenarios().items():
            is_raw = scenario.get("is_raw", False)
            query = f"SELECT * FROM {seed.schema}.orders"
            if not is_raw:
                query += " {where_cond}"
            _, error = await conn.execute(
                "INSERT INTO public.queries (query_slug, description, query_raw, provider, parser, "
                "is_raw, is_cached, cache_timeout, cache_refresh, program_id, program_slug, "
                "created_at, user_filtering, user_filter_options) "
                "VALUES ($1, $2, $3, 'db', 'pgSQLParser', $4, false, 0, 0, 1, $5, now(), $6, $7::text::jsonb)",
                seed.slug(name),
                f"qs live e2e user_filtering: {name}",
                query,
                is_raw,
                scenario.get("program_slug", "default"),
                scenario.get("enabled", True),
                json.dumps(scenario["options"]),
            )
            assert not error, f"inserting slug {name}: {error}"


async def _drop(seed: FilterSeed) -> None:
    from asyncdb import AsyncDB

    db = AsyncDB("pg", dsn=_dsn())
    async with await db.connection() as conn:
        for name in _scenarios():
            await conn.execute("DELETE FROM public.queries WHERE query_slug = $1", seed.slug(name))
        await conn.execute(f"DROP SCHEMA IF EXISTS {seed.schema} CASCADE")


@pytest.fixture(scope="module")
def identity(live_server: str) -> Identity:
    """Log in and keep the caller's identity."""
    user, password = _credentials()
    if not (user and password):
        pytest.skip("No credentials: set QS_LIVE_USER/QS_LIVE_PASSWORD or AUTH_TEST_EMAIL/AUTH_TEST_PASSWORD.")
    payload = asyncio.run(_login(live_server, user, password))
    session = payload.get("session") or {}
    scheme = payload.get("token_type") or "Bearer"
    return Identity(
        user_id=int(payload["user_id"]),
        superuser=bool(session.get("superuser")),
        headers={"Authorization": f"{scheme} {payload['token']}"},
    )


@pytest.fixture(scope="module")
def orders(identity: Identity) -> Iterator[FilterSeed]:
    """Seed the orders table and one slug per scenario; drop them afterwards."""
    if missing := asyncio.run(_missing_columns()):
        pytest.skip(f"public.queries lacks {sorted(missing)}: apply docs/sql/user_filtering.sql")
    suffix = secrets.token_hex(4)
    seed = FilterSeed(schema=f"qs_live_uf_{suffix}", prefix=f"qs_live_uf_{suffix}")
    try:
        asyncio.run(_create(seed, identity))
        yield seed
    finally:
        asyncio.run(_drop(seed))


@pytest.fixture
async def user_client(
    live_server: str, identity: Identity, orders: FilterSeed
) -> AsyncIterator[aiohttp.ClientSession]:
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(base_url=live_server, headers=identity.headers, timeout=timeout) as session:
        yield session


async def _order_ids(resp: aiohttp.ClientResponse) -> list[int]:
    body = await resp.text()
    assert resp.status == 200, f"HTTP {resp.status}: {body[:500]}"
    return sorted(row["order_id"] for row in json.loads(body))


async def _assert_denied(resp: aiohttp.ClientResponse) -> None:
    """403 that never names the rule, attribute or program that failed."""
    body = await resp.text()
    assert resp.status == 403, f"HTTP {resp.status}: {body[:500]}"
    for secret in ("owner_id", MISSING_ATTRIBUTE, FOREIGN_PROGRAM):
        assert secret not in body, f"403 body leaks {secret!r}: {body[:500]}"


class TestFiltering:
    async def test_control_slug_without_flag_returns_every_row(
        self, user_client: aiohttp.ClientSession, orders: FilterSeed
    ) -> None:
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug("unfiltered"))) as resp:
            assert await _order_ids(resp) == [1, 2, 3, 4]

    async def test_only_own_rows(self, user_client: aiohttp.ClientSession, orders: FilterSeed) -> None:
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug("filtered"))) as resp:
            assert await _order_ids(resp) == [1, 3]

    async def test_caller_filter_is_combined_with_the_rule(
        self, user_client: aiohttp.ClientSession, orders: FilterSeed
    ) -> None:
        async with user_client.post(
            SLUG_ROUTE.format(slug=orders.slug("filtered")), json={"where_cond": {"amount": 30}}
        ) as resp:
            assert await _order_ids(resp) == [3]

    async def test_spoof_from_query_string(
        self, user_client: aiohttp.ClientSession, identity: Identity, orders: FilterSeed
    ) -> None:
        async with user_client.get(
            SLUG_ROUTE.format(slug=orders.slug("filtered")), params={"owner_id": str(identity.other_user_id)}
        ) as resp:
            assert await _order_ids(resp) == [1, 3]

    @pytest.mark.parametrize("key", ["where_cond", "filter"])
    async def test_spoof_from_json_body(
        self, user_client: aiohttp.ClientSession, identity: Identity, orders: FilterSeed, key: str
    ) -> None:
        body = {key: {"owner_id": identity.other_user_id}}
        async with user_client.post(SLUG_ROUTE.format(slug=orders.slug("filtered")), json=body) as resp:
            assert await _order_ids(resp) == [1, 3]

    async def test_optional_rule_with_missing_attribute_is_skipped(
        self, user_client: aiohttp.ClientSession, orders: FilterSeed
    ) -> None:
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug("optional_attr"))) as resp:
            assert await _order_ids(resp) == [1, 3]

    async def test_default_program_is_allowed(
        self, user_client: aiohttp.ClientSession, orders: FilterSeed
    ) -> None:
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug("default_program"))) as resp:
            assert await _order_ids(resp) == [1, 3]

    async def test_superuser_bypass(
        self, user_client: aiohttp.ClientSession, identity: Identity, orders: FilterSeed
    ) -> None:
        if not identity.superuser:
            pytest.skip("The live test account is not a superuser")
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug("bypass"))) as resp:
            assert await _order_ids(resp) == [1, 2, 3, 4]


class TestDenials:
    @pytest.mark.parametrize("scenario", ["missing_attr", "foreign_program", "raw"])
    async def test_denied_with_generic_403(
        self, user_client: aiohttp.ClientSession, orders: FilterSeed, scenario: str
    ) -> None:
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug(scenario))) as resp:
            await _assert_denied(resp)

    async def test_invalid_options_never_run_unfiltered(
        self, user_client: aiohttp.ClientSession, orders: FilterSeed
    ) -> None:
        async with user_client.get(SLUG_ROUTE.format(slug=orders.slug("bad_options"))) as resp:
            body = await resp.text()
            assert resp.status == 500, f"HTTP {resp.status}: {body[:500]}"
        assert "order_id" not in body

    async def test_anonymous_is_rejected(
        self, anonymous_client: aiohttp.ClientSession, orders: FilterSeed
    ) -> None:
        async with anonymous_client.get(SLUG_ROUTE.format(slug=orders.slug("filtered"))) as resp:
            assert resp.status == 401


class TestMultiQuery:
    async def test_multiquery_over_a_filtered_slug_is_refused_with_403(
        self, user_client: aiohttp.ClientSession, identity: Identity, orders: FilterSeed
    ) -> None:
        """MultiQuery filtering is a follow-up of FEAT-184: until then it must refuse."""
        body = {"queries": {"orders": {"slug": orders.slug("filtered")}}}
        async with user_client.post(MULTI_ROUTE, json=body) as resp:
            assert str(identity.other_user_id) not in await resp.text()
            await _assert_denied(resp)
