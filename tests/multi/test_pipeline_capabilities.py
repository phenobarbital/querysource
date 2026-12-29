"""Capability classification of loaded MultiQuery pipelines (FEAT-189, TASK-1000)."""

from pathlib import Path
from typing import Any

import pytest

import querysource.queries.multi.transformations as transformations
from querysource.outputs.destinations import DESTINATION_REGISTRY
from querysource.queries.multi import (
    EXPORT_DESTINATIONS,
    KEYED_WRITE_DESTINATIONS,
    LOCAL_TRANSFORMS,
    pipeline_capabilities,
)

_CHILD = {"a": {"slug": "child"}}
_SECRET = "s3cr3t-marker"


def test_read_only_pipeline_needs_only_execute() -> None:
    """Slug children and local transforms need only the base action."""
    options = {"Transform": [{"tOrder": {}}]}
    assert pipeline_capabilities(_CHILD, {}, [], options) == {"slug:multi_execute"}


@pytest.mark.parametrize(
    ("queries", "files", "sources", "options", "action"),
    [
        (_CHILD, {"f": {}}, [], {}, "slug:multi_source"),
        (_CHILD, {}, [{"S3Source": {}}], {}, "slug:multi_source"),
        ({"a": {"query": "SELECT 1"}}, {}, [], {}, "slug:multi_raw"),
        ({"a": {"slug": "child", "remote": True}}, {}, [], {}, "slug:multi_remote"),
        ({"a": {"slug": "child", "pre-hook": "SELECT 1"}}, {}, [], {}, "slug:multi_write"),
        ({"a": {"slug": "child", "post-hook": "SELECT 1"}}, {}, [], {}, "slug:multi_write"),
        *[(_CHILD, {}, [], {"Output": [{name: {}}]}, "slug:multi_export") for name in sorted(EXPORT_DESTINATIONS)],
        *[(_CHILD, {}, [], {"Output": [{name: {}}]}, "slug:multi_write") for name in sorted(KEYED_WRITE_DESTINATIONS)],
        (_CHILD, {}, [], {"Transform": [{"GoogleMaps": {}}]}, "slug:multi_export"),
    ],
)
def test_capability_per_feature(queries: dict, files: dict, sources: list, options: dict, action: str) -> None:
    """Each risky feature adds exactly its own action to the base one."""
    assert pipeline_capabilities(queries, files, sources, options) == {"slug:multi_execute", action}


@pytest.mark.parametrize(
    ("sources", "options", "name"),
    [
        ([], {"Output": [{"ToFTP": {"password": _SECRET}}]}, "ToFTP"),
        ([{"FtpSource": {"password": _SECRET}}], {}, "FtpSource"),
        ([], {"Transform": [{"Exec": {"code": _SECRET}}]}, "Exec"),
    ],
)
def test_unknown_output_source_or_transform_is_refused(sources: list, options: dict, name: str) -> None:
    """Unknown components are refused by name, without echoing their configuration."""
    with pytest.raises(ValueError) as error:
        pipeline_capabilities(_CHILD, {}, sources, options)
    assert name in str(error.value)
    assert _SECRET not in str(error.value)


@pytest.mark.parametrize("option", ["Output", "Transform"])
@pytest.mark.parametrize("value", [{"ToS3": {}}, "ToS3", None, ["ToS3"]])
def test_malformed_output_or_transform_is_refused(option: str, value: Any) -> None:
    """A shape that cannot be classified is refused."""
    with pytest.raises(ValueError):
        pipeline_capabilities(_CHILD, {}, [], {option: value})


@pytest.mark.parametrize(
    ("queries", "sources"),
    [({"a": "child"}, []), (_CHILD, ["S3Source"])],
)
def test_malformed_child_or_source_is_refused(queries: dict, sources: list) -> None:
    """A child or source entry that is not a mapping is refused."""
    with pytest.raises(ValueError):
        pipeline_capabilities(queries, {}, sources, {})


def test_every_registered_destination_is_classified() -> None:
    """A new destination must be classified before it can be used with a key."""
    assert set(DESTINATION_REGISTRY) <= EXPORT_DESTINATIONS | KEYED_WRITE_DESTINATIONS


def test_every_transform_module_is_classified() -> None:
    """A new transform module must be classified before it can be used with a key."""
    folder = Path(transformations.__file__).parent
    modules = {p.stem for p in folder.glob("*.py")} - {"__init__", "abstract"}
    assert modules <= LOCAL_TRANSFORMS
    assert (folder / "google").is_dir()
