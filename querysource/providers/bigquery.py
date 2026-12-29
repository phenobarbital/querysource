"""
Google BigQuery Provider.

This module provides a Database provider for Google BigQuery.
"""
import asyncio
from typing import Any, Union

from aiohttp import web
from asyncdb.exceptions import DriverError, NoDataFound, ProviderError
from google.api_core.exceptions import BadRequest, NotFound

from ..exceptions import DataNotFound, ParserError, QueryException
from ..models import QueryModel
from ..parsers.bigquery import BigQueryParser
from ..qsurl import capabilities as qsurl_caps
from ..types.validators import is_empty
from .sql import sqlProvider


class bigqueryProvider(sqlProvider):
    """
    bigqueryProvider.

    Provider for Google BigQuery.
    """

    __parser__ = BigQueryParser
    #: FEAT-180: parser renders the partial-matching operators.
    capabilities = sqlProvider.capabilities | {qsurl_caps.TEXT_MATCH, qsurl_caps.RANGE}

    def __init__(
        self,
        slug: str = '',
        query: Any = None,
        qstype: str = '',
        definition: Union[QueryModel, dict] = None,  # Model Object or a dictionary defining a Query.
        conditions: dict = None,
        request: web.Request = None,
        **kwargs
    ):
        self.is_raw = False
        super().__init__(
            slug=slug,
            query=query,
            qstype=qstype,
            definition=definition,
            conditions=conditions,
            request=request,
            **kwargs
        )

    async def columns(self):
        """Return the columns (fields) involved on the query (when possible).
        """
        if self._query:
            try:
                async with await self._connection.connection() as conn:
                    stmt, _ = await conn.execute(f"{self._query} LIMIT 0")
                    self._columns = [a.name for a in stmt.schema]
            except AttributeError as ex:
                raise ParserError(
                    f"Invalid Query or Column for query: {self._query}"
                ) from ex
        return self._columns

    async def describe_columns(self) -> list[dict]:
        """Return typed columns from a BigQuery dry run without fetching results.

        Returns:
            ``[{'name': <column>, 'type': <BigQuery type name>}]``, or ``[]`` when there is no query.

        Raises:
            ParserError: When the statement cannot be described.
        """
        if not self._query:
            return []
        try:
            async with await self._connection.connection() as conn:
                client = conn._connection
                job_config = conn.get_query_config(dry_run=True, use_query_cache=False)
                loop = asyncio.get_running_loop()
                job = await loop.run_in_executor(
                    None,
                    lambda: client.query(self._query, job_config=job_config),
                )
                schema = job.schema
            return [{"name": field.name, "type": self._column_type(field)} for field in schema]
        except (AttributeError, BadRequest, NotFound) as ex:
            raise ParserError(f"Invalid Query or Column for query: {self._query}") from ex

    @staticmethod
    def _column_type(field: Any) -> str:
        """Return the column type: arrays are text, and INTEGER is the 64-bit type."""
        if getattr(field, "mode", None) == "REPEATED":
            return "STRING"
        return "INT64" if field.field_type == "INTEGER" else field.field_type

    def accepts(self) -> str:
        return None

    async def query(self):
        """Run a query on the Data Provider.
        """
        error = None
        try:
            async with await self._connection.connection() as conn:
                result, error = await conn.query(self._query, factory='pandas')
            if error:
                return [result, error]
            if not is_empty(result):
                # check if return a dataframe instead
                self._result = result
                return [self._result, error]
            else:
                raise self.NotFound(
                    'QS: Empty Result'
                )
        except (DataNotFound, NoDataFound) as ex:
            raise self.NotFound(
                f'QS: Empty Result: {ex}'
            ) from ex
        except (ProviderError, DriverError) as ex:
            raise QueryException(
                f"Query Error: {ex}"
            ) from ex
        except Exception as err:
            self._logger.exception(err, stack_info=False)
            raise self.Error(
                "Query: Error",
                exception=err,
                code=406
            ) from err
