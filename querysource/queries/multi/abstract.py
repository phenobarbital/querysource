"""
AbstractMulti — Unified base class for all MultiQuery processing steps.

Provides shared boilerplate (init, async context manager, lifecycle methods)
and introspection classmethods for documentation generation.
"""
import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Union

import pandas as pd

from ...exceptions import DataNotFound, QueryException
from ._introspect import SchemaIntrospectable

logger = logging.getLogger(__name__)


class AbstractMulti(SchemaIntrospectable, ABC):
    """Unified base class for all MultiQuery processing steps.

    Provides shared boilerplate (kwargs-based init, async context manager,
    lifecycle methods) and introspection classmethods for documentation
    and schema generation.

    Subclasses should set the ``_category`` class attribute to classify
    themselves (e.g. ``"Operators"``, ``"Transformations"``, ``"Components"``).
    """

    _category: str = "Components"

    def __init__(self, data: Union[dict, pd.DataFrame], **kwargs) -> None:
        """Initialise the processing step.

        Args:
            data: Input data — either a dict of DataFrames or a single DataFrame.
            **kwargs: Arbitrary keyword arguments stored as instance attributes.
        """
        self.data = data
        for k, v in kwargs.items():
            setattr(self, k, v)

    # ------------------------------------------------------------------
    # Async context manager
    # ------------------------------------------------------------------

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        if exc_type is not None:
            if exc_type is asyncio.CancelledError:
                await self.close()
                return False  # let cancellation propagate
            if issubclass(exc_type, DataNotFound):
                # "No rows" is a result, not a failure: keep the DataNotFound
                # type (and its 404 code) so MultiQS and the HTTP handlers can
                # map it to an empty response instead of an error envelope.
                await self.close()
                return False
            raise QueryException(
                f"MultiQuery Error: {exc_value!s}"
            ) from exc_value
        await self.close()

    # ------------------------------------------------------------------
    # Lifecycle methods
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the step — called by ``__aenter__``.

        Override in subclasses for pre-run validation.
        """

    @abstractmethod
    async def run(self):
        """Execute the processing step.

        Must be implemented by every concrete subclass.
        """

    async def close(self) -> None:
        """Clean up after the step — called by ``__aexit__``."""

    # ------------------------------------------------------------------
    # Debug helper
    # ------------------------------------------------------------------

    def _print_info(self, df: pd.DataFrame) -> None:
        """Report frame size without logging data or column names."""
        logger.debug("MultiQuery rows=%d columns=%d", *df.shape)
