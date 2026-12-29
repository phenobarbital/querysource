"""Modin output format (best-effort on pandas >= 3).

modin <= 0.37.1 declares ``pandas < 2.4``, which is incompatible with the
project's ``pandas >= 3`` floor. The ``[modin]`` extra only resolves where a
pandas override is applied: in this source checkout (``uv sync --extra modin``)
or downstream with your own ``uv`` override.
"""
from querysource.exceptions import QueryException

from .abstract import OutputFormat


class modinFormat(OutputFormat):
    """Returns a Pandas Dataframe from a Resultset.

    .. warning:: Best-effort on pandas >= 3

       modin <= 0.37.1 declares ``pandas < 2.4``.  This output format is
       available only when modin imports successfully.  A failure importing
       ``modin.config`` or ``distributed`` is surfaced as a
       ``QueryException``; Dask client, modin configuration and later
       ``modin.pandas`` import errors propagate unchanged.
       Install with ``uv pip install --override overrides.txt
       "querysource[modin]"``, where the file contains ``pandas>=3.0,<4``.
       Without an override, ``pip`` and ``uv pip`` hit a resolver conflict.
    """
    def __init__(self):
        try:
            import modin.config as modin_cfg
            from distributed import Client
        except Exception as exc:  # modin may fail on import against pandas 3
            raise QueryException(
                "modinFormat requires a working modin install, best-effort on pandas 3 "
                "(uv pip install --override overrides.txt 'querysource[modin]', "
                f"with pandas>=3.0,<4 in overrides.txt): {exc}"
            ) from exc
        from ...conf import MODIN_SERVER

        try:
             # Check if client is already initialized
             self.client = Client.current()
        except ValueError:
             self.client = Client(MODIN_SERVER)

        modin_cfg.Engine.put("dask")  # Modin will use HDK
        modin_cfg.IsExperimental.put(True)

    async def serialize(self, result, error, *args, **kwargs):
        import modin.pandas as pd
        from pandas import errors as pd_errors
        df = None
        try:
            # result = [dict(row) for row in result]
            df = pd.DataFrame(
                *args,
                data=result,
                **kwargs
            )
            self._result = df
        except pd_errors.EmptyDataError as err:
            error = Exception(f"Error with Empty Data: error: {err}")
        except pd_errors.ParserError as err:
            self.logger.error(error)
            error = Exception(f"Error parsing Data: error: {err}")
        except ValueError as err:
            self.logger.error(error)
            error = Exception(f"Error Parsing a Column, error: {err}")
        except Exception as err:
            self.logger.error(error)
            error = Exception(f"ModinFormat: Error on Data: error: {err}")
        return (df, error)
