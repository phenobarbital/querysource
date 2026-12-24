"""One log format for ad-hoc queries (FEAT-186)."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any


def log_raw_query(
    logger: logging.Logger,
    origin: str,
    query: Any,
    *,
    driver: str | None = None,
    datasource: str | None = None,
    parameters: Mapping[str, Any] | None = None,
) -> None:
    """Write one DEBUG line describing an ad-hoc query.

    Only parameter names are logged, because values can hold personal data.

    Args:
        logger: Logger of the calling component.
        origin: Entry point label, for example ``queries/run``.
        query: Query text, or the dict used by document databases.
        driver: Driver that runs the query.
        datasource: Datasource name, if any.
        parameters: Query parameters or conditions.
    """
    logger.debug(
        "%s driver=%s datasource=%s parameters=%s query=%r",
        origin,
        driver,
        datasource,
        sorted(str(name) for name in parameters or ()),
        query,
    )
