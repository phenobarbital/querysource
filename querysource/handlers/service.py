"""
QueryResource.

Handler to accessing querysource objects from API.
"""
import contextlib
from datetime import datetime, timezone
from typing import Optional

# for aiohttp
from aiohttp import web
from asyncdb.exceptions import ConnectionTimeout, ProviderError  # QuerySource Query, Executor, etc

from ..auth import ResourceType
from ..auth.query_scope import scoped_request, validate_selectors
from ..conf import CSV_DEFAULT_DELIMITER, CSV_DEFAULT_QUOTING
from ..exceptions import (
    DriverError,
    ParserError,
    QueryException,
    SlugNotFound,
    UserFilterDenied,
)
from ..interfaces.protected_tables import ProtectedTableError, ensure_sql_writable

# Output
from ..outputs import DataOutput
from ..semantic.exceptions import SemanticFieldDenied
from ..tenant_errors import TenantError
from ..tenants import QueryIdentity
from ..types import graph_ouputs, mime_supported
from .abstract import AbstractHandler


class QueryService(AbstractHandler):

    async def run_queries(self, request: web.Request) -> web.Response:
        """run_queries

        Description: simple user interface to making queries directly to QuerySource.
        tags:
        - QuerySource
        produces:
        - application/json

        Returns:
            web.Response: Data retrieved by Query.
        """
        app = request.app
        tpl = app['templating']
        return await tpl.view(
            filename='querysource.html',
            content_type='text/html'
        )

    async def run_query(self, request: web.Request) -> web.Response:
        """run_query

        Description: Run arbitrary queries with parameters and return response.
        tags:
        - QuerySource
        produces:
        - application/json

        Returns:
            web.Response: Data retrieved by Query.
        """
        options = {}
        params = self.query_parameters(request)
        _format: str = 'json'  # TODO: adding support for outputs.
        try:
            options = await self.json_data(request)
        except (TypeError, ValueError):
            options = {}
        queryformat = self.format(request, params, _format)
        try:
            query = options.pop('query')
        except KeyError as ex:
            raise self.Error(
                message="Option *query* was not found in payload.",
                code=400
            ) from ex
        try:
            driver = options.pop('driver')
        except KeyError:
            driver = 'db'
        if not options:
            options = {}
        output_args = {
            "filename": None,
            "download": False,
            "writer_options": {},
        }
        # get conditions
        conditions = {**options, **params}
        # FEAT-182: free SQL — same gates as QueryExecutor._enforce_payload.
        await self._enforce_pbac(
            request,
            resource_type=ResourceType.RAW_QUERY,
            resource_name="raw_query",
            action="raw_query:execute",
        )
        await self._enforce_pbac(
            request,
            resource_type=ResourceType.DRIVER,
            resource_name=driver,
            action="driver:use",
        )
        # A driver option may also name a registered datasource, whose credentials the SQL then uses.
        await self._enforce_named_datasource(request, driver)
        if driver == "pg_admin":
            # pg_admin connects with the full-access DB* credentials.
            await self._enforce_pbac(
                request,
                resource_type=ResourceType.DATASOURCE,
                resource_name="pg_admin",
                action="datasource:use",
            )
        if query := await self.get_source(
                request,
                slug=None,
                query=query,
                conditions=conditions,
                driver=driver
        ):
            try:
                await query.build_provider()
            except ParserError as err:
                raise self.Error(
                    message="Error parsing Query",
                    exception=err
                ) from err
            except (ProviderError, DriverError) as err:
                raise self.Error(
                    message="Connection Error",
                    exception=err,
                    code=503
                ) from err
            # query columns
            try:
                output = DataOutput(request, query=query, ctype=queryformat, slug=None, **output_args)
                return await output.response()
            except (ProviderError, DriverError) as err:
                raise self.Error(
                    message="DataOutput Error",
                    exception=err,
                    code=402
                ) from err
            except web.HTTPException:
                raise
            except (QueryException, Exception) as ex:
                raise self.Except(
                    message="Error on Query",
                    exception=ex
                ) from ex
        else:
            raise self.Error(
                message="Unable to get Provider for Query"
            )

    async def query(self, request):
        """
        ---
        description: Allow make Database Queries to Navigator or any external database or source.
        summary: get a Query by Slug (Named Queries)
        tags:
        - QuerySource
        produces:
        - application/json + application/xml + application/html
        parameters:
        - name: slug
            description: slug Id of Query
            in: path
            required: true
            type: string
        responses:
            "200":
                description: returns valid data
            "204":
                description: No Data was found
            "403":
                description: Forbidden Execution
            "404":
                description: Query with name doesn't exists
            "405":
                description: invalid HTTP Method
            "406":
                description: Query Error
        """
        options = {}
        params = self.query_parameters(request)
        args = self.match_parameters(request)
        writer_options = {}
        _format: Optional[str] = None
        try:
            options = await self.json_data(request)
        except (TypeError, ValueError):
            options = {}
        try:
            slug: str = args['slug']
            try:
                slug, _format = slug.split(':')
            except ValueError:
                pass
            del args['slug']
        except KeyError:
            slug: str = None
        except Exception as err:  # pylint: disable=W0703
            return self.NotFound(
                message="QS: Error with parameters.", exception=err
            )
        # Authorize before provider work. Scoped policies first read the saved definition.
        #
        # Owner-aware evaluation: TenantQueryHandler.query() stashes the
        # resolved (path-based) tenant selector on request['qs_tenant']
        # before delegating here (querysource/handlers/tenant.py); legacy
        # v2/v3 callers never set it, so tenant stays None. When the tenant
        # feature is active for this app (qs_tenant_registry published by
        # QuerySource.qs_start), resolve the real QueryIdentity and use the
        # tenant-isolated evaluator (_enforce_owned_slug, a shallow copy
        # with a fresh, per-request policy-decision cache) so decisions
        # never leak across tenants via the shared app-level evaluator
        # cache — the same convention MultiQuery's
        # _preflight_multiquery_owned already applies. Apps that never
        # adopted the tenant feature (no qs_tenant_registry) keep the
        # original, unchanged _enforce_pbac path.
        tenant = request.get('qs_tenant')
        registry = request.app.get("qs_tenant_registry")
        if slug is None:
            # FEAT-182: direct driver route (/api/v2/queries/{driver}/...) —
            # there is no definition to own, so the request is decided by
            # driver:query on the driver (and never touches the tenant
            # registry). A missing driver name is a 404 (fail-closed).
            await self._enforce_pbac(
                request,
                resource_type=ResourceType.DRIVER,
                resource_name=args.get('driver'),
                action="driver:query",
            )
        elif registry is not None:
            try:
                store = registry.resolve(tenant)
            except web.HTTPNotFound:
                raise
            except Exception as exc:  # pylint: disable=W0703
                self.logger.warning(
                    "QueryService ownership pre-flight error (fail-closed): %s",
                    exc,
                )
                raise web.HTTPNotFound() from exc
            identity = QueryIdentity(store=store, slug=slug)
            await self._enforce_owned_slug(
                request,
                identity=identity,
                action="slug:execute",
            )
        else:
            await self._enforce_pbac(
                request,
                resource_type=ResourceType.SLUG,
                resource_name=slug,
                action="slug:execute",
            )
        if slug:
            validate_selectors(request, options)
        # get the format: returns a valid MIME-Type string to use in DataOutput
        try:
            _format = params['queryformat']
            del params['queryformat']
        except KeyError:
            pass
        # extracting params from FORMAT:
        try:
            _format, tpl = _format.split('=')
        except (AttributeError, ValueError):
            tpl = None
        if tpl:
            try:
                report = options['_report_options']
            except (TypeError, KeyError):
                report = {}
            writer_options = {
                "template": tpl,
                **report
            }
        queryformat = self.format(request, params, _format)
        ## will be a downloadable resource
        try:
            download = params['_download']
            del params['_download']
        except KeyError:
            download = False
        ## default filename for export:
        try:
            filename = params['_filename']
            del params['_filename']
        except KeyError:
            filename = None
        # Many other parsing options:
        if _format == 'csv':
            try:
                writer_options = options['_csv_options']
                del options['_csv_options']
            except (TypeError, KeyError):  # default options:
                writer_options = {
                    "delimiter": CSV_DEFAULT_DELIMITER,
                    "quoting": CSV_DEFAULT_QUOTING
                }
        else:
            try:
                writer_options = options['_output_options']
                del options['_output_options']
            except (TypeError, KeyError):
                pass
            try:
                del options['_csv_options']
            except (TypeError, KeyError):
                pass
        if queryformat in graph_ouputs:
            ## TODO: add default options
            writer_options = {}
        try:
            writer_options = options['_graph_options']
            del options['_graph_options']
        except (TypeError, KeyError):  # default options:
            pass
        output_args = {
            "filename": filename,
            "download": download,
            "writer_options": writer_options,
        }
        if not options:
            options = {}
        # get conditions
        conditions = {**options, **params}
        try:
            # Owner-aware execution: TenantQueryHandler.query() stashes the
            # resolved tenant selector on request['qs_tenant'] before
            # delegating here (querysource/handlers/tenant.py); legacy v2/v3
            # callers never set it, so tenant stays None (QS's own default,
            # AC-3 "existing legacy tenant conditions must not redirect
            # storage" — behavior is unchanged for every non-tenant route).
            tenant = request.get('qs_tenant')
            if query := await self.get_source(
                request, slug, conditions, driver=args, tenant=tenant,
                definition=request.get('qs_definition'),
            ):
                try:
                    await query.build_provider()
                except (UserFilterDenied, SemanticFieldDenied) as err:
                    # FEAT-184: generic 403, never naming the rule that failed.
                    raise self.Error(
                        message=str(err),
                        exception=err,
                        code=403,
                        detail={"code": "access_denied"},
                    ) from err
                except SlugNotFound as err:
                    raise self.Error(
                        message=f"Slug Not Found: {slug}",
                        exception=err,
                        code=400
                    ) from err
                except TenantError as err:
                    # Preserve the ownership error's own stable machine code
                    # (invalid_tenant=400, tenant_not_available/query_not_found=404,
                    # tenant_store_unavailable=503, tenant_write_forbidden=403,
                    # tenant_worker_unsupported=502) — spec §"New ownership
                    # errors" requires "use the current error envelope for
                    # new codes", never a collapsed generic 500.
                    raise self.Error(
                        message=str(err),
                        exception=err,
                        code=err.code
                    ) from err
                except ParserError as err:
                    raise self.Error(
                        message=f"Error parsing Query Slug {slug}",
                        exception=err
                    ) from err
                except (ProviderError, DriverError) as err:
                    raise self.Error(
                        message="Connection Error",
                        exception=err,
                        code=503
                    ) from err
                except Exception as ex:
                    raise self.Except(
                        message="Unknown Error on Query",
                        exception=ex
                    ) from ex
                # PBAC: enforce datasource:use and driver:use after provider is resolved.
                await self._enforce_source_use(request, query)
                # query columns
                if not queryformat:
                    if ctype := query.accepts():
                        queryformat = mime_supported[ctype]
                try:
                    output = DataOutput(
                        request,
                        query=query,
                        ctype=queryformat,
                        slug=slug,
                        **output_args
                    )
                    return await output.response()
                except ConnectionTimeout as err:
                    raise DriverError(
                        f"Connection Timeout: {err}"
                    ) from err
                except (ProviderError, DriverError) as err:
                    raise self.Error(
                        message="DataOutput Error",
                        exception=err,
                        code=402
                    ) from err
                except web.HTTPException:
                    raise
                except (QueryException, Exception) as ex:
                    raise self.Except(
                        message=f"Error on Query: {slug}",
                        exception=ex
                    ) from ex
            else:
                raise self.Error(
                    message=f"Unable to get Provider for slug: {slug}"
                )
        except web.HTTPException:
            raise
        except (ProviderError, DriverError) as err:
            raise self.Error(
                message='Query Failed',
                exception=err,
                code=503
            ) from err
        except (QueryException, Exception) as ex:
            raise self.Except(
                message="Uncaught Error on Query",
                exception=ex
            ) from ex

    async def _authorize_inspection(self, request: web.Request, slug: str, options: dict) -> None:
        """Apply definition-scoped execution rules to legacy preview and column routes."""
        if not scoped_request(request):
            return
        registry = request.app.get("qs_tenant_registry")
        if not registry or not slug:
            raise web.HTTPNotFound()
        store = registry.resolve(request.get("qs_tenant"))
        await self._enforce_owned_slug(request, QueryIdentity(store, slug), "slug:execute")
        validate_selectors(request, options)

    async def get_columns(self, request):
        """
        Return the columns associated to a Named Query.
        """
        params = self.query_parameters(request)
        args = self.match_parameters(request)
        try:
            options = await self.json_data(request)
        except (TypeError, ValueError):
            options = {}
        try:
            slug: str = args.pop('slug')
            with contextlib.suppress(ValueError):
                slug, _ = slug.split(':')
        except KeyError:
            slug: str = None
        if not params:
            params = {}
        if not options:
            options = {}
        await self._authorize_inspection(request, slug, options)
        conditions = {**options, **params}
        try:
            # Owner-aware execution — see the same comment in query() above.
            tenant = request.get('qs_tenant')
            if query := await self.get_source(
                request, slug, conditions, driver=args, tenant=tenant,
                definition=request.get('qs_definition'),
            ):
                try:
                    await query.build_provider()
                except (UserFilterDenied, SemanticFieldDenied) as err:
                    # FEAT-184: generic 403, never naming the rule that failed.
                    response_obj = {
                        'status': 'error',
                        'message': err.message
                    }
                    return self.error(response=response_obj, status=403)
                except SlugNotFound as err:
                    response_obj = {
                        'status': 'empty',
                        'message': err.message
                    }
                    return self.error(response=response_obj, status=404)
                except TenantError as err:
                    # See the same comment in query() above — preserve the
                    # error's own stable machine code, never collapse to 500.
                    response_obj = {
                        'status': 'error',
                        'message': err.message
                    }
                    return self.error(response=response_obj, status=err.code)
                except ParserError as err:
                    return self.Error(
                        message=f"Error parsing Query Slug {slug}",
                        exception=err
                    )
                except (ProviderError, DriverError) as err:
                    return self.Error(
                        message="Connection Error",
                        exception=err,
                        code=503
                    )
                await self._enforce_source_use(request, query)
                # query columns
                try:
                    columns = await query.columns()
                    if not columns:
                        # using the *columns* attribute in definition:
                        if definition := query.get_definition():
                            columns = definition.get('attributes', {}).get('columns', [])
                    if not columns:
                        columns = []
                    headers = {
                        "X-Columns": f"{columns!r}",
                        "X-Slug": str(slug),
                    }
                    if not columns:
                        headers['X-Message'] = "No Columns found"
                    if queryformat := query.accepts():
                        queryformat = mime_supported[queryformat]
                    if queryformat:
                        headers['Content-Type'] = queryformat
                    return self.no_content(headers=headers)
                except (ProviderError, DriverError, QueryException) as err:
                    return self.Error(
                        message="Columns Error",
                        exception=err,
                        code=402
                    )
            else:
                return self.Error(
                    message=f"Unable to get Provider for slug: {slug}"
                )
        except (ProviderError, DriverError) as err:
            return self.Error(
                message='Error on query Columns',
                exception=err,
                code=503
            )
        except (QueryException, Exception) as ex:
            raise self.Except(
                message="Unknown Error on Column Fn",
                exception=ex
            ) from ex

    async def columns(self, request):
        """
        ---
        description: Extract Columns associated to a Named Query
        summary: get columns of a Query by Slug (Named Queries)
        tags:
        - QuerySource
        produces:
        - application/json
        parameters:
        - name: slug
          description: slug Id of Query
          in: path
          required: true
          type: string
        responses:
            "200":
                description: returns valid data
            "204":
                description: No Data was found
            "403":
                description: Forbidden Execution
            "404":
                description: Query with name doesn't exists
            "405":
                description: invalid HTTP Method
            "406":
                description: Query Error
        """
        options = {}
        params = self.query_parameters(request)
        args = self.match_parameters(request)
        try:
            options = await self.json_data(request)
        except (TypeError, ValueError):
            options = {}
        try:
            slug: str = args['slug']
            _format: str = 'json'
            try:
                slug, _format = slug.split(':')
            except ValueError:
                pass
            del args['slug']
        except KeyError:
            slug: str = None
            _format: str = 'json'
        except Exception as err:  # pylint: disable=W0703
            return self.NotFound(message="QS: Error with parameters.", exception=err)
        # get the format: returns a valid MIME-Type string to use in DataOutput
        self.format(request, params, _format)
        ## will be a downloadable resource
        try:
            del params['_download']
        except KeyError:
            pass
        ## default filename for export:
        try:
            del params['_filename']
        except KeyError:
            pass
        # Many other parsing options:
        try:
            del options['_csv_options']
        except (TypeError, KeyError):  # default options:
            pass
        if not options:
            options = {}
        # get conditions
        await self._authorize_inspection(request, slug, options)
        conditions = {**options, **params}
        try:
            # Owner-aware execution — see the same comment in query() above.
            tenant = request.get('qs_tenant')
            if query := await self.get_source(
                request, slug, conditions, driver=args, tenant=tenant,
                definition=request.get('qs_definition'),
            ):
                try:
                    await query.build_provider()
                except (UserFilterDenied, SemanticFieldDenied) as err:
                    # FEAT-184: generic 403, never naming the rule that failed.
                    response_obj = {
                        'status': 'error',
                        'message': err.message
                    }
                    return self.error(response=response_obj, status=403)
                except SlugNotFound as err:
                    response_obj = {
                        'status': 'empty',
                        'message': err.message
                    }
                    return self.error(response=response_obj, status=404)
                except TenantError as err:
                    # See the same comment in query() above — preserve the
                    # error's own stable machine code, never collapse to 500.
                    response_obj = {
                        'status': 'error',
                        'message': err.message
                    }
                    return self.error(response=response_obj, status=err.code)
                except ParserError as err:
                    return self.Error(
                        message=f"Error parsing Query Slug {slug}",
                        exception=err
                    )
                except (ProviderError, DriverError) as err:
                    return self.Error(
                        message="Connection Error",
                        exception=err,
                        code=503
                    )
                await self._enforce_source_use(request, query)
                # query columns
                try:
                    columns = await query.columns()
                    return self.json_response(columns, status=200)
                except (ProviderError, DriverError, QueryException) as err:
                    return self.Error(
                        message="Columns Error",
                        exception=err,
                        code=402
                    )
            else:
                return self.Error(
                    message=f"Unable to get Provider for slug: {slug}"
                )
        except (ProviderError, DriverError) as err:
            return self.Error(
                message='Error on query Columns',
                exception=err,
                code=503
            )
        except (QueryException, Exception) as ex:
            raise self.Except(
                message="Unknown Error on Column Fn",
                exception=ex
            ) from ex

    async def test_slug(self, request: web.Request) -> web.StreamResponse:
        """test_slug.

        description: Test an existing Slug (returning the query created by Source)
        summary: get a Query by Slug (Named Queries)
        tags:
        - QuerySource
        produces:
        - application/json
        parameters:
        - name: slug
          description: slug Id of Query
          in: path
          required: true
          type: string
        responses:
            "200":
                description: returns valid data
            "204":
                description: No Data was found
            "403":
                description: Forbidden Execution
            "404":
                description: Query with name doesn't exists
            "405":
                description: invalid HTTP Method
            "406":
                description: Query Error
        """
        options = {}
        started = datetime.now(timezone.utc)
        params = self.query_parameters(request)
        args = self.match_parameters(request)
        works = True
        ignore_query = 0
        execution = None
        try:
            ignore_query = params['ignore_query']
            del params['ignore_query']
        except KeyError:
            ignore_query = False
        try:
            options = await self.json_data(request)
        except (TypeError, ValueError):
            pass
        if not options:
            options = {}
        try:
            slug: str = args['slug']
            _format: str = 'json'
            try:
                slug, _format = slug.split(':')
            except ValueError:
                pass
            del args['slug']
        except KeyError:
            slug: str = None
            _format: str = 'json'
        except Exception as err:  # pylint: disable=W0703
            return self.NotFound(message="QS: Error with parameters.", exception=err)
        # get the format: returns a valid MIME-Type string to use in DataOutput
        if not params:
            params = {}
        try:
            queryformat = self.format(request, params, _format)
        except ValueError:
            queryformat = 'json'
        # get conditions
        await self._authorize_inspection(request, slug, options)
        conditions = {**options, **params}
        try:
            # Owner-aware execution — see the same comment in query() above.
            tenant = request.get('qs_tenant')
            query = await self.get_source(
                request, slug, conditions, driver=args, tenant=tenant,
                definition=request.get('qs_definition'),
            )
            await query.build_provider()
            await self._enforce_source_use(request, query)
            result, error = await query.dry_run()
            if error:
                works = False
            # EXPLAIN ANALYZE executes the statement, so a write would really happen.
            ensure_sql_writable(result, source="test_slug")
            # making dry-run to test if query works:
            try:
                explain, error = await query.provider.connection().query(f"EXPLAIN ANALYZE {result}")
                if error:
                    works = False
                elif explain is not None:
                    execution = explain.pop()['QUERY PLAN']
            except Exception as err:  # pylint: disable=W0718
                error = f"Failed Query: {err}"
                works = False
            ended = datetime.now(timezone.utc)
            generated_at = (ended - started).total_seconds()
            if queryformat == 'json':
                result = result.replace('\r\n', ' ')
                resultset = {
                    "slug": slug,
                    "works": works,
                    "error": error,
                    "generated": generated_at,
                    "execution": execution
                }
                if not ignore_query:
                    resultset['conditions'] = conditions
                    resultset['query'] = result
                return self.json_response(resultset, status=200)
            elif queryformat in ('txt', 'plain', 'raw'):
                return self.response(
                    response=result,
                    content_type='text/plain'
                )

        except web.HTTPException:
            raise
        except ProtectedTableError as err:
            raise self.Error(message=str(err), exception=err, code=403) from err
        except (UserFilterDenied, SemanticFieldDenied) as err:
            # FEAT-184: generic 403, never naming the rule that failed.
            raise self.Error(
                message=str(err),
                exception=err,
                code=403,
                detail={"code": "access_denied"},
            ) from err
        except SlugNotFound as err:
            return self.NotFound(message=f"{err!s}", exception=err)
        except TenantError as err:
            # See the same comment in query() above — preserve the error's
            # own stable machine code, never collapse to 500.
            return self.Error(
                message=str(err),
                exception=err,
                code=err.code
            )
        except ParserError as err:
            return self.Error(
                message=f"Error parsing Query Slug {slug}",
                exception=err
            )
        except (ProviderError, DriverError) as err:
            return self.Error(
                message="Connection Error",
                exception=err,
                code=503
            )
        except Exception as ex:
            raise self.Except(
                message="Unknown Error on Query",
                exception=ex
            ) from ex
        finally:
            await query.close()

    async def clean_cache(self, request):
        """
        ---
        description: Clean the redis Cache associated to a Named Query
        summary: Clean the Redis Cache
        tags:
        - QuerySource
        produces:
        - application/json
        parameters:
        - name: slug
          description: slug Id of Query
          in: path
          required: true
          type: string
        responses:
            "202":
                description: Accepted, the Cache will be erased
            "204":
                description: No Data was found
            "403":
                description: Forbidden Execution
            "404":
                description: Query with name doesn't exists
            "405":
                description: invalid HTTP Method
            "406":
                description: Query Error
        """
        slug = request.match_info.get('slug')
        response_obj = {
            'x-status': 'empty',
            'x-message': f'Service Not Implemented, yet!: {slug}'
        }
        raise self.Except(
            message=f'Service Not Implemented, yet!: {slug}',
            headers=response_obj,
            code=501
        )
