"""Tests for the OData error envelope."""

import pytest

from querysource.odata import ERROR_STATUS, ODataError
from querysource.qsurl.errors import QSUrlError


@pytest.mark.parametrize("kind,status", sorted(ERROR_STATUS.items()))
def test_error_envelope(kind: str, status: int) -> None:
    """Every OData error kind exposes its configured HTTP status and envelope."""
    err = ODataError(kind, "msg", target="$filter")

    assert err.status == status
    assert err.to_dict() == {"error": {"code": kind, "message": "msg", "target": "$filter"}}


def test_no_target_omitted() -> None:
    """The optional target is absent when no target was supplied."""
    assert ODataError("parse", "msg").to_dict() == {"error": {"code": "parse", "message": "msg"}}


def test_unknown_kind_raises() -> None:
    """Unknown OData error kinds fail at construction time."""
    with pytest.raises(ValueError, match="unknown OData error kind"):
        ODataError("unknown", "msg")


@pytest.mark.parametrize(
    ("qsurl_kind", "odata_kind"),
    [("parse", "parse"), ("lower", "parse"), ("unsupported", "unsupported"), ("cost", "cost")],
)
def test_from_qsurl(qsurl_kind: str, odata_kind: str) -> None:
    """QSUrlError kinds map to the corresponding OData error kinds."""
    err = ODataError.from_qsurl(QSUrlError(qsurl_kind, "msg"))

    assert err.kind == odata_kind
    assert err.message == "msg"
    assert err.target is None
