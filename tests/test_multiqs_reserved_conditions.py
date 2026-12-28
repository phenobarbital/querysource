"""Request conditions must not redefine a stored pipeline (brief multiquery-preflight)."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import querysource.queries.multi as multiqs_module
from querysource.exceptions import DriverError
from querysource.queries.multi import RESERVED_CONDITION_KEYS, MultiQS

_RESERVED = sorted(RESERVED_CONDITION_KEYS)
_SLUG_CHILD = {"queries": {"a": {"slug": "child_a"}}}
_RAW_CHILD = {"queries": {"a": {"query": "SELECT 1", "driver": "pg"}}}


class _Stop(Exception):
    """Raised by the fake ThreadQuery so query() stops right after dispatch."""


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Record what each child would run, without running it."""
    calls: dict = {}

    def _fake_thread_query(name, query, request, queue, **kwargs):
        calls[name] = {"query": dict(query), **kwargs}
        raise _Stop()

    monkeypatch.setattr(multiqs_module, "ThreadQuery", _fake_thread_query)
    return calls


def _stored(body: dict, query_raw: str = "SELECT 1") -> MultiQS:
    """Build a MultiQS for a stored slug the way the HTTP handler does."""
    definition = SimpleNamespace(identity=None, runtime=SimpleNamespace(provider="db"), revision="r")
    repo = SimpleNamespace(
        registry=SimpleNamespace(resolve=lambda tenant: None), get=AsyncMock(return_value=definition)
    )
    mqs = MultiQS(slug="parent", query=body, conditions=body)
    mqs.get_slug = AsyncMock(return_value=SimpleNamespace(query_raw=query_raw))
    mqs.get_definition_repository = AsyncMock(return_value=repo)
    return mqs


@pytest.mark.parametrize("key", _RESERVED)
async def test_plain_slug_rejects_reserved_key(captured: dict, key: str) -> None:
    """A body cannot replace the slug, tenant or dispatch target of a plain slug."""
    with pytest.raises(DriverError, match="request conditions"):
        await _stored({key: "x"}).query()
    assert captured == {}


@pytest.mark.parametrize("pipeline", [_SLUG_CHILD, _RAW_CHILD], ids=["slug_child", "raw_child"])
@pytest.mark.parametrize("key", _RESERVED)
async def test_stored_child_rejects_reserved_key(captured: dict, key: str, pipeline: dict) -> None:
    """A body cannot redefine a child of a stored pipeline."""
    with pytest.raises(DriverError, match="request conditions"):
        await _stored({"a": {key: "x"}}, json.dumps(pipeline)).query()
    assert captured == {}


async def test_ordinary_conditions_still_reach_the_query(captured: dict) -> None:
    """Filters keep working for plain slugs and stored children."""
    with pytest.raises(Exception):  # _Stop is re-wrapped by self.Error(...)
        await _stored({"store_id": 42}).query()
    assert captured["parent"]["query"] == {"slug": "parent", "store_id": 42}

    with pytest.raises(Exception):
        await _stored({"a": {"store_id": 42}}, json.dumps(_SLUG_CHILD)).query()
    assert captured["a"]["query"] == {"slug": "child_a", "store_id": 42}


async def test_plain_slug_ignores_files_and_sources_from_the_body(
    captured: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the slug runs; body files and sources never start."""
    file_source = MagicMock()
    monkeypatch.setattr(multiqs_module, "FileSource", file_source)
    mqs = _stored({"files": {"f": {"path": "/x.csv"}}, "sources": {"S3Source": {"bucket": "b"}}})
    with pytest.raises(Exception):
        await mqs.query()
    assert list(captured) == ["parent"]
    assert mqs._files == {}
    assert mqs._sources == []
    file_source.assert_not_called()


async def test_stored_remote_child_still_runs_remotely(captured: dict) -> None:
    """remote/worker are honoured when the stored definition sets them."""
    pipeline = {"queries": {"a": {"slug": "child_a", "remote": True, "worker": "qw:8888"}}}
    with pytest.raises(Exception):
        await _stored({}, json.dumps(pipeline)).query()
    remote = captured["a"]["remote_config"]
    assert (remote.host, remote.port) == ("qw", 8888)
