"""Client-safe OData failures and their HTTP statuses."""

from __future__ import annotations

from ..exceptions import QueryException
from ..qsurl.errors import QSUrlError

ERROR_STATUS: dict[str, int] = {
    "parse": 400,
    "unsupported": 501,
    "cost": 400,
    "not_found": 404,
    "schema": 500,
    "unauthorized": 401,
    "forbidden": 403,
    "method_not_allowed": 405,
    "unavailable": 503,
    "execution": 500,
}
_QSURL_KINDS: dict[str, str] = {"parse": "parse", "lower": "parse", "unsupported": "unsupported", "cost": "cost"}


class ODataError(QueryException):
    """Client-safe OData failure.

    Args:
        kind: A key of ERROR_STATUS.
        message: Text safe to return to the client.
        target: Optional name of the offending option or property.

    Raises:
        ValueError: When kind is not a key of ERROR_STATUS.
    """

    def __init__(self, kind: str, message: str, *, target: str | None = None) -> None:
        if kind not in ERROR_STATUS:
            raise ValueError(f"unknown OData error kind: {kind!r}")
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.target = target

    @property
    def status(self) -> int:
        """HTTP status for the kind."""
        return ERROR_STATUS[self.kind]

    def to_dict(self) -> dict:
        """Return ``{"error": {"code", "message"[, "target"]}}``."""
        error: dict[str, str] = {"code": self.kind, "message": self.message}
        if self.target is not None:
            error["target"] = self.target
        return {"error": error}

    @classmethod
    def from_qsurl(cls, err: QSUrlError) -> ODataError:
        """Map a QSUrlError to its client-safe OData error kind."""
        kind = _QSURL_KINDS.get(err.kind, "parse")
        return cls(kind, err.message)
