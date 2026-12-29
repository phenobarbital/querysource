"""The OData documentation names every setting and route, and its examples build (spec AC14)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from querysource.odata.schema import build_schema

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = (
    "ODATA_ENABLED",
    "ODATA_BASE_URL",
    "ODATA_RESOURCE_URI",
    "ODATA_AUTHORIZATION_URI",
    "ODATA_PAGE_SIZE",
    "ODATA_SCHEMA_CACHE_TTL",
    "ODATA_NAMESPACE",
)


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", SETTINGS)
def test_setting_documented(name):
    assert name in _read("docs", "ODATA.md")
    assert name in _read("docs", "env.example")


def test_routes_documented():
    text = _read("docs", "ODATA.md")
    for route in ("`/odata`", "`/odata/`", "/odata/$metadata", "/odata/{entity_set}", "/odata/{entity_set}/$count"):
        assert route in text


def test_slug_examples_build():
    blocks = re.findall(r"```json\n(.*?)```", _read("docs", "ODATA.md"), re.S)
    examples = [json.loads(block)["odata"] for block in blocks]
    assert any("key" in example for example in examples)
    assert any("stable_order" in example for example in examples)
    described = [{"name": "store_id", "type": "int4"}, {"name": "sale_day", "type": "date"}]
    for example in examples:
        build_schema("Sales", "sales", "1", example, described)


def test_qsurl_doc_lists_range():
    text = _read("docs", "QSURL.md")
    for provider in ("pgProvider", "bigqueryProvider"):
        assert f"| `{provider}` | sql + `text_match, range` |" in text
    assert "merged with the first" in text


def test_changelog_has_entry():
    unreleased = _read("CHANGES.rst").split("\n5.4.0 ", 1)[0]
    assert "FEAT-188" in unreleased
    assert "``range``" in unreleased
