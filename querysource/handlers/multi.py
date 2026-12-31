import functools
import json
import time
import traceback
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from aiohttp import web
from navigator_auth.abac.policies.abstract import PolicyEffect
from navigator_auth.abac.policies.resource_policy import ResourcePolicy
from navigator_auth.conf import (
    AUTH_API_KEY_IDENTITY_KEY,
    AUTH_MECHANISM_APIKEY,
    AUTH_MECHANISM_KEY,
    AUTH_SESSION_OBJECT,
)
from pandas import DataFrame

from ..auth import ResourceType
from ..auth.enforcement import build_eval_context, evaluate, resolve_evaluator
from ..auth.identity_tokens import DelegatedIdentityError, SourceIdentityContext
from ..auth.query_scope import QueryScope, scoped_request, validate_selectors
from ..conf import CSV_DEFAULT_DELIMITER, CSV_DEFAULT_QUOTING
from ..connections import QueryConnection
from ..exceptions import (
    DataNotFound,
    DriverError,
    OutputError,
    ParserError,
    QueryAccessDenied,
    QueryException,
    SlugNotFound,
    UserFilterDenied,
)
from ..outputs import DataOutput
from ..queries import MultiQS
from ..queries.multi import (
    RESERVED_CONDITION_KEYS,
    WRITE_DESTINATIONS,
    _declares_hooks,
    _has_raw_child,
    _output_step_names,
    pipeline_capabilities,
)
from ..queries.multi.operators import Filter, GroupBy
from ..semantic.exceptions import SemanticError, SemanticFieldDenied
from ..semantic.governance import principal_from_session
from ..semantic.models import SemanticResource
from ..tenant_errors import TenantError
from ..tenants import QueryIdentity
from .abstract import AbstractHandler

#: Reserved device for the synthetic check; no real key may use it.
_NIL_DEVICE = "00000000-0000-0000-0000-000000000000"
#: The shipped enforcing deny that must be loaded (policies/apikeys.yaml).
_KEY_DEFAULT_DENY = "apikey_multiquery_default_deny"
#: Reserved in Phase 1: refused even with a grant.
_RESERVED_CAPABILITIES = frozenset({"slug:multi_raw", "slug:multi_remote"})


def _matches_key_scope(grant: ResourcePolicy, parent: str, action: str) -> bool:
    """Allow a standalone slug wildcard only for device-scoped MultiQuery execution."""
    resources = {(p.resource_type, p.pattern) for p in grant._resource_patterns}
    if resources == {(ResourceType.SLUG, "*")}:
        return (
            action == "slug:multi_execute"
            and grant._actions == {action}
            and grant._subjects.auth_methods == {AUTH_MECHANISM_APIKEY}
            and all(device is not None for _, device in grant._subjects.api_keys or ())
        )
    return (
        action in grant._actions
        and (ResourceType.SLUG, parent) in resources
        and not any("*" in pattern or "?" in pattern for kind, pattern in resources if kind == ResourceType.SLUG)
    )


class QueryHandler(AbstractHandler):

    async def _preflight_multiquery(
        self,
        request: web.Request,
        slugs: list,
        files: list,
        has_raw_query: bool,
        *,
        write_access: bool = False,
    ) -> None:
        """All-or-nothing PBAC pre-flight for MultiQuery.

        Calls Guardian.filter_resources() once per non-empty resource-type
        bucket. If any one component is denied, raises web.HTTPNotFound
        immediately — the entire MultiQuery is rejected.

        Args:
            request: The current aiohttp web request.
            slugs: List of slug/query names to check with slug:execute.
            files: List of file keys to check with slug:execute (files are
                treated as named-query resources).
            has_raw_query: True if the payload contains any raw inline query;
                triggers a single raw_query:execute check.
            write_access: True when the inline Output uses a WRITE_DESTINATIONS
                step (FEAT-155) or an inline query declares a pre/post-hook
                (FEAT-157); triggers datasource:use on pg_admin.

        Raises:
            web.HTTPNotFound: When any component is denied, or when the
                user session is absent.
        """
        guardian = request.app.get('security')
        if guardian is None:
            return  # PBAC disabled — fast-path no-op

        session = await self._get_user_session(request)
        if session is None:
            self.logger.info("MultiQuery PBAC denied: no user session")
            raise web.HTTPNotFound()

        try:
            # Scoped slugs are checked individually against the actual parent
            # and resolved children. A batch of names has no owner evidence.
            if slugs and scoped_request(request):
                guardian.is_authenticated(request)
            elif slugs:
                r = await guardian.filter_resources(
                    resources=slugs,
                    request=request,
                    resource_type=ResourceType.SLUG,
                    action="slug:execute",
                )
                if r.denied:
                    self.logger.info(
                        "MultiQuery PBAC denied: slugs=%s", r.denied
                    )
                    raise web.HTTPNotFound()

            if files:
                r = await guardian.filter_resources(
                    resources=files,
                    request=request,
                    resource_type=ResourceType.SLUG,
                    action="slug:execute",
                )
                if r.denied:
                    self.logger.info(
                        "MultiQuery PBAC denied: files=%s", r.denied
                    )
                    raise web.HTTPNotFound()

            if has_raw_query:
                await self._enforce_pbac(
                    request,
                    resource_type=ResourceType.RAW_QUERY,
                    resource_name="raw_query",
                    action="raw_query:execute",
                )

            if write_access:
                # FEAT-155: write-capable Output steps run on DB* credentials.
                await self._enforce_pbac(
                    request,
                    resource_type=ResourceType.DATASOURCE,
                    resource_name="pg_admin",
                    action="datasource:use",
                )
        except web.HTTPNotFound:
            raise  # already the correct exception
        except Exception as exc:  # Guardian internal errors (AccessDenied, etc.)
            self.logger.warning(
                "MultiQuery PBAC pre-flight error (fail-closed): %s", exc
            )
            raise web.HTTPNotFound() from exc

    async def _preflight_multiquery_owned(
        self,
        request: web.Request,
        slugs: list,
        files: list,
        has_raw_query: bool,
    ) -> None:
        """Check real resolved QueryIdentity objects before executing batches.

        This preflight checks actual saved child slugs, not output aliases.
        It resolves each slug to its QueryIdentity and enforces ownership
        using a detached evaluator with cleared cache for tenant isolation.

        Files and raw actions preserve existing behavior (no ownership check).

        Args:
            request: The current aiohttp web request.
            slugs: List of slug/query names to check with slug:execute.
            files: List of file keys (not checked - existing behavior).
            has_raw_query: True if raw query present (not checked - existing behavior).

        Raises:
            web.HTTPNotFound: When any slug ownership check fails.
        """
        # Files and raw queries use existing behavior (no ownership check)
        if not slugs:
            return

        # PBAC disabled check
        if request.app.get("security") is None:
            return

        # Same source of truth execution uses: TenantQueryHandler.query()
        # stashes the resolved (path-based) tenant selector on
        # request['qs_tenant'] before delegating here — NOT the query
        # string, which the tenant route never populates (the selector
        # lives in the URL path). Reading request.query.get("tenant")
        # here would silently preflight against the default/legacy store
        # while MultiQS then executes with the real path tenant — an
        # authz/execution mismatch.
        tenant = request.get('qs_tenant')

        # Get the registry from the app. Published as app["qs_tenant_registry"]
        # by QuerySource.qs_start (TASK-720) — verified against
        # querysource/services.py. A missing key means this app has not
        # adopted the tenant feature at all (same "legacy, not wired up"
        # case TASK-723/724 handle for the management handlers): skip this
        # tenant-specific check and rely on the existing alias-based
        # _preflight_multiquery PBAC check above, which still applies.
        registry = request.app.get("qs_tenant_registry")
        if registry is None:
            if scoped_request(request):
                raise web.HTTPNotFound()
            return

        # Once the tenant feature IS active for this app, a resolution
        # failure must fail closed (AC-1 "fail-closed errors"), matching
        # the sibling _preflight_multiquery's own
        # "except Exception ... raise web.HTTPNotFound()" convention just
        # above — never silently allow an unverifiable batch through.
        try:
            store = registry.resolve(tenant)
        except web.HTTPNotFound:
            raise
        except Exception as exc:
            self.logger.warning(
                "MultiQuery ownership pre-flight error (fail-closed): %s", exc
            )
            raise web.HTTPNotFound() from exc

        # Check each slug for ownership
        for slug in slugs:
            identity = QueryIdentity(store=store, slug=slug)
            try:
                await self._enforce_owned_slug(
                    request,
                    identity=identity,
                    action="slug:execute",
                )
            except web.HTTPNotFound:
                self.logger.info(
                    "MultiQuery ownership denied: slug=%s tenant=%s",
                    slug,
                    tenant or "default",
                )
                raise

    async def _authorize_key(
        self,
        request: web.Request,
        queries: dict,
        files: dict,
        sources: list,
        options: dict,
    ) -> None:
        """Check the verified device and the active policies for every required capability.

        A denied Boolean is not evidence: for each action the policy that decided
        is inspected, for the real key and for a synthetic device of the same owner.

        Args:
            request: The verified API-key request.
            queries: The ``queries`` mapping of the loaded pipeline.
            files: The ``files`` mapping of the loaded pipeline.
            sources: The normalized ``sources`` list of the loaded pipeline.
            options: The remaining pipeline options, ``Output`` and ``Transform`` included.

        Raises:
            web.HTTPForbidden: For missing or inconsistent key evidence, an unsupported pipeline
                component, or policy evidence that is missing, ambiguous or errored.
            web.HTTPNotFound: When a named policy denies the key a required capability.
        """

        def refuse(category: str) -> web.HTTPForbidden:
            # The category only: never a policy, a step configuration, the key or the device.
            self.logger.warning("Keyed MultiQuery refused: %s", category)
            return web.HTTPForbidden()

        session = request.get("user_session")
        claims = session.get(AUTH_SESSION_OBJECT) if isinstance(session, dict) else None
        identity = request.get(AUTH_API_KEY_IDENTITY_KEY)
        if (
            request.get("authenticated") is not True
            or request.get(AUTH_MECHANISM_KEY) != AUTH_MECHANISM_APIKEY
            or not isinstance(identity, tuple)
            or len(identity) != 2
        ):
            raise refuse("missing key evidence")
        owner, device = identity
        if (
            type(owner) is not int  # bool is not an owner id
            or not isinstance(device, str)
            or not device
            or device.lower() == _NIL_DEVICE
            or not isinstance(claims, dict)
        ):
            raise refuse("invalid key evidence")
        claimed = claims.get("user_id")
        try:
            agrees = type(claimed) in (int, str) and int(claimed) == owner
        except ValueError:
            agrees = False
        if not agrees:
            raise refuse("key owner does not match the claims")

        try:
            needed = pipeline_capabilities(queries, files, sources, options)
        except ValueError as err:
            raise refuse("unsupported pipeline component") from err
        if needed & _RESERVED_CAPABILITIES:
            raise refuse("reserved pipeline component")

        definition = request.get("qs_definition")
        parent = getattr(getattr(definition, "identity", None), "slug", None)
        # A parent holding glob characters would turn its "exact" pattern into a wildcard.
        if not isinstance(parent, str) or not parent or "*" in parent or "?" in parent:
            raise refuse("missing or ambiguous parent slug")
        _, evaluator = resolve_evaluator(request, detached=True)
        index = getattr(evaluator, "_index", None)
        if index is None:
            raise refuse("no policy snapshot")

        def named(name: str) -> ResourcePolicy:
            """Return the only loaded policy called ``name``, or refuse."""
            matches = index.get_all_by_name(name) if name else []
            if len(matches) != 1:
                raise refuse("missing or ambiguous policy evidence")
            return matches[0]

        def enforcing(policy: ResourcePolicy, effect: PolicyEffect) -> bool:
            return policy.effect == effect and policy.enforcing is True

        try:
            default_deny = named(_KEY_DEFAULT_DENY)
            if not enforcing(default_deny, PolicyEffect.DENY):
                raise refuse("default deny is not enforcing")
            floor = default_deny.priority
            for policy in index.all():
                if any(dev == _NIL_DEVICE for _, dev in policy._subjects.api_keys or ()):
                    raise refuse("a policy selects the reserved device")

            real = build_eval_context(userinfo=claims, user=claims, session=session, request=request)
            synthetic = build_eval_context(userinfo=claims, user=claims, session=session, request=request)
            if scoped_request(request):
                scope = QueryScope.from_definition(definition)
                scope.bind(real)
                scope.bind(synthetic)
            synthetic.api_key_identity = (owner, _NIL_DEVICE)
            # The engine reads these two; a context that lost either one proves nothing.
            if (
                real.auth_mechanism != AUTH_MECHANISM_APIKEY
                or real.api_key_identity != (owner, device.lower())
                or synthetic.auth_mechanism != AUTH_MECHANISM_APIKEY
                or synthetic.api_key_identity != (owner, _NIL_DEVICE)
            ):
                raise refuse("key evidence not accepted by the evaluator")

            for action in sorted(needed):
                probe = await evaluate(evaluator, synthetic, ResourceType.SLUG, parent, action)
                if probe.allowed is not False:
                    raise refuse("synthetic device allowed")
                blocker = named(probe.matched_policy)
                if not enforcing(blocker, PolicyEffect.DENY) or blocker.priority < floor:
                    raise refuse("synthetic denial without an enforcing deny")

                decision = await evaluate(evaluator, real, ResourceType.SLUG, parent, action)
                if not decision.matched_policy:
                    raise refuse("unmatched or errored decision")
                if not decision.allowed:
                    self.logger.info("Keyed MultiQuery denied: capability not granted")
                    raise web.HTTPNotFound()
                grant = named(decision.matched_policy)
                subjects = grant._subjects
                selectors = subjects.api_keys or set()
                if not (
                    enforcing(grant, PolicyEffect.ALLOW)
                    and grant.priority > floor
                    and AUTH_MECHANISM_APIKEY in (subjects.auth_methods or ())
                    and (owner, device.lower()) in selectors
                    and (owner, None) not in selectors
                    and _matches_key_scope(grant, parent, action)
                ):
                    raise refuse("allow without a scoped grant")
        except (AttributeError, TypeError, ValueError) as err:
            raise refuse("policy evidence unavailable") from err
        request["qs_capabilities"] = needed

    async def _authorize_children(
        self,
        request: web.Request,
        definitions: Mapping[str, Any],
        queries: Mapping[str, Any],
        *,
        selectors: Mapping[str, Any] | None = None,
    ) -> None:
        """Apply the single-query route's datasource and driver checks to every child.

        A semantic child is checked against the datasource its resource names,
        and a raw child on the ``pg_admin`` driver also needs that datasource.

        Args:
            request: The current request, so that key-specific policies apply.
            definitions: The loaded definitions of the stored children, by alias.
            queries: The configuration of all children; raw ones have no definition.
            selectors: Per-alias filters or top-level selectors for inline pipelines.

        Raises:
            web.HTTPNotFound: When a datasource or a driver is denied, or a
                semantic resource cannot be read.
        """
        if request.app.get("security") is None:
            return
        datasources: set[str] = set()
        drivers: set[str] = set()
        unresolved: set[str] = set()
        for alias, definition in definitions.items():
            if scoped_request(request):
                cfg = queries[alias]
                scope = QueryScope.from_definition(definition)
                if selectors is not None:
                    if request.get("qs_definition") is None:
                        if not scope.matches(selectors) or not scope.matches(request.query):
                            raise web.HTTPNotFound()
                    values = selectors.get(alias)
                    if isinstance(values, Mapping) and not scope.matches(values):
                        raise web.HTTPNotFound()
                if not scope.matches({key: cfg[key] for key in ("program_id", "program_slug") if key in cfg}):
                    raise web.HTTPNotFound()
                _, store = MultiQS.resolve_child_owner(
                    cfg, request.get("qs_tenant"), request.app["qs_tenant_registry"]
                )
                await self._enforce_owned_slug(
                    request, QueryIdentity(store, cfg["slug"]), "slug:execute", definition=definition,
                    alias=alias if request.get("qs_definition") is None else None,
                )
            provider = getattr(definition.runtime, "provider", None) or "db"
            if provider != "semantic":
                datasources.add(provider)
                continue
            try:
                resource = SemanticResource.from_yaml(definition.runtime.query_raw or "")
            except SemanticError as err:
                self.logger.warning("Unable to read a semantic resource; error_type=%s", type(err).__name__)
                raise web.HTTPNotFound() from err
            if resource.connection:
                datasources.add(resource.connection)
            else:
                # The names semanticProvider uses when the resource names no connection.
                unresolved.add("default")
                drivers.add(QueryConnection().default_driver_name)
        for cfg in queries.values():
            if not isinstance(cfg, Mapping) or cfg.get("slug"):
                continue
            if cfg.get("datasource"):
                datasources.add(cfg["datasource"])
            else:
                driver = cfg.get("driver") or "pg"
                drivers.add(driver)
                if driver == "pg_admin":
                    unresolved.add("pg_admin")
        await self._enforce_sources(request, datasources, drivers, unresolved)

    async def _authorize_pipeline(
        self, request: web.Request, queries: dict, files: dict, sources: list, options: dict
    ) -> None:
        """Run the key decision for API keys, then the existing request-aware preflights.

        ``MultiQS`` awaits it with the definition it is about to execute, so the
        decision covers the stored children and not only the request body.

        Args:
            request: The current aiohttp web request.
            queries: The ``queries`` mapping of the pipeline.
            files: The ``files`` mapping of the pipeline.
            sources: The normalized ``sources`` list of the pipeline.
            options: The remaining pipeline options, ``Output`` included.

        Raises:
            web.HTTPNotFound: When any component is denied.
            web.HTTPForbidden: For a keyed request with unsafe or inconclusive evidence.
        """
        if request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY:
            await self._authorize_key(request, queries, files, sources, options)
        slugs = [
            cfg["slug"] for cfg in queries.values()
            if isinstance(cfg, dict) and cfg.get("slug")
        ]
        has_raw = _has_raw_child(queries)
        await self._preflight_multiquery(
            request,
            slugs=slugs,
            files=list(files),
            has_raw_query=has_raw,
            write_access=bool(
                _output_step_names(options.get("Output")) & WRITE_DESTINATIONS
                or any(_declares_hooks(cfg) for cfg in queries.values())
            ),
        )
        await self._preflight_multiquery_owned(
            request, slugs=[] if scoped_request(request) else slugs, files=list(files), has_raw_query=has_raw
        )

    async def columns(self, request: web.Request) -> web.StreamResponse:
        """Column inspection for a stored multi definition.

        Uses ``request['qs_definition'].runtime.columns_definition`` when the tenant
        dispatcher stashed a definition. HEAD answers 204 with ``X-Columns``/``X-Slug``
        (plus ``X-Message: No Columns found`` when empty). PATCH answers 200 with the
        list, or the legacy 204 ``No Columns available`` when empty. Without a
        definition the legacy 204 is returned unchanged (v3 callers).
        """
        definition = request.get('qs_definition')
        columns = list(getattr(definition.runtime, 'columns_definition', None) or []) if definition else []
        if definition is not None and request.method == 'HEAD':
            headers = {
                'Content-Type': 'application/json',
                'X-Columns': f"{columns!r}",
                'X-Slug': str(definition.identity.slug),
            }
            if not columns:
                headers['X-Message'] = 'No Columns found'
            return self.no_content(headers=headers)
        if columns:
            return self.json_response(columns, status=200)
        raise self.no_content(
            headers={
                'Content-Type': 'application/json',
                'X-Message': 'No Columns available',
            }
        )

    async def test_slug(self, request: web.Request) -> web.StreamResponse:
        """Validate a stored multi definition without executing it (FEAT-151).

        Requires ``request['qs_definition']`` (set by TenantQueryHandler). Resolves each
        saved child's owner with ``MultiQS.resolve_child_owner``, checks existence with
        the definition repository and ownership with ``_enforce_owned_slug``, and returns
        the single dry-run envelope extended with ``kind``, ``children``, ``files``,
        ``sources`` and ``warnings``. Never builds executors, opens datasource
        connections, or runs EXPLAIN.
        """
        started = datetime.now(timezone.utc)
        definition = request.get('qs_definition')
        if definition is None:
            return self.error(response={'message': 'No stored definition to test.'}, status=400)
        params = self.query_parameters(request) or {}
        ignore_query = bool(params.pop('ignore_query', False))
        args = self.match_parameters(request) or {}
        _slug_arg = args.get('slug')
        _format = 'json'
        if isinstance(_slug_arg, str) and ':' in _slug_arg:
            try:
                _, _format = _slug_arg.split(':')
            except ValueError:
                pass
        try:
            queryformat = self.format(request, params, _format)
        except ValueError:
            queryformat = 'json'
        tenant = request.get('qs_tenant')
        registry = request.app.get('qs_tenant_registry')
        repo = request.app.get('qs_definition_repository')
        security = request.app.get('security')
        warnings: list = []
        payload: dict = {}

        raw = getattr(definition.runtime, 'query_raw', None) or ''
        parsed = None
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except (TypeError, ValueError):
                parsed = None
        if isinstance(parsed, dict) and (
            'queries' in parsed or 'files' in parsed or 'sources' in parsed
        ):
            payload = parsed
        else:
            warnings.append(
                "query_raw is not a multi-query payload; MultiQS will fall back to "
                "single-query mode"
            )
            payload = {}

        children: list = []
        for alias, cfg in (payload.get('queries') or {}).items():
            if not isinstance(cfg, dict):
                cfg = {}
            child_slug = cfg.get('slug')
            if not child_slug:
                # Raw inline query child ('query' key, no stored slug) — no
                # definition to own-check (S5, same convention as the
                # execution preflight's files/raw handling).
                children.append({
                    'alias': alias,
                    'slug': None,
                    'kind': 'raw',
                    'tenant': None,
                    'store': None,
                    'exists': None,
                    'allowed': None,
                    'error': None,
                })
                continue
            child_tenant, store = MultiQS.resolve_child_owner(cfg, tenant, registry)
            store_repr = f"{store.schema}.{store.table}" if store is not None else None
            identity = QueryIdentity(store=store, slug=child_slug)
            exists = True
            error = None
            child = None
            try:
                child = await repo.get(identity)
            except TenantError as terr:
                # 503: the store could not be read, so existence is unknown.
                exists = None if terr.code == 503 else False
                error = terr.error_code
            allowed = None
            if security is not None:
                try:
                    if child is None and scoped_request(request):
                        raise web.HTTPNotFound()
                    await self._enforce_owned_slug(
                        request, identity=identity, action='slug:execute', definition=child
                    )
                    allowed = True
                except web.HTTPNotFound:
                    allowed = False
            children.append({
                'alias': alias,
                'slug': child_slug,
                'kind': 'slug',
                'tenant': child_tenant,
                'store': store_repr,
                'exists': exists,
                'allowed': allowed,
                'error': error,
            })

        works = all(
            c['exists'] is not False and c['allowed'] is not False and c['error'] is None
            for c in children
        )

        sources: list = []
        for entry in MultiQS._normalize_sources(payload.get('sources', [])):
            if isinstance(entry, dict):
                sources.extend(entry.keys())

        resultset = {
            'slug': definition.identity.slug,
            'kind': 'multi',
            'works': works,
            'error': None,
            'generated': (datetime.now(timezone.utc) - started).total_seconds(),
            'execution': None,
            'tenant': tenant,
            'store': f"{definition.identity.store.schema}.{definition.identity.store.table}",
            'children': children,
            'files': sorted((payload.get('files') or {}).keys()),
            'sources': sources,
            'warnings': warnings,
        }
        if not ignore_query:
            resultset['conditions'] = params
            resultset['query'] = payload

        if queryformat in ('txt', 'plain', 'raw'):
            return self.response(
                response=json.dumps(payload, indent=2),
                content_type='text/plain'
            )
        return self.json_response(resultset, status=200)

    async def query(self, request: web.Request) -> web.StreamResponse:
        total_time = 0
        started_at = time.monotonic()
        options = {}
        params = self.query_parameters(request)
        args = self.match_parameters(request)
        slug = args.get('slug', None)
        _format: str = 'json'
        writer_options = {}
        try:
            slug, _format = slug.split(':')
        except (ValueError, AttributeError):
            pass
        # A stored pipeline run by an API key: the body may only filter children and pick the format.
        keyed = bool(slug) and request.get(AUTH_MECHANISM_KEY) == AUTH_MECHANISM_APIKEY
        keyed_conditions: dict = {}
        if keyed:
            # json_data() turns unreadable JSON into None, so a keyed body is decoded here.
            raw_body = await request.read()
            try:
                options = json.loads(raw_body) if raw_body.strip() else {}
            except ValueError as err:
                raise web.HTTPBadRequest() from err
            if not isinstance(options, dict) or options.keys() & {"queries", "files", "sources", "Output"}:
                raise web.HTTPBadRequest()
        else:
            try:
                options = await self.json_data(request)
            except (TypeError, ValueError):
                options = {}
        # if option is None, then no JSON was sent:
        if options is None and slug is None:
            raise self.Error(
                reason="No JSON Data",
                message="No valid JSON data was not found in payload.",
                code=400
            )
        elif options is None:
            options = {}
        if slug and scoped_request(request):
            await self._preflight_multiquery_owned(request, [slug], [], False)
            validate_selectors(request, options)
            for key in ("tenant", "program_slug", "program_id"):
                options.pop(key, None)
        # if no return, then we don't need to return anything:
        self.no_return: bool = options.pop('no_return', False)
        ## Getting data from Queries or Files
        if not slug:
            data = {}
            _queries = options.get('queries', {})
            _files = options.get('files', {})
            _sources = options.get('sources', {})
            if not (_queries or _files or _sources):  # Check if all inputs are effectively empty
                raise self.Error(
                    message='Invalid POST Option passed to MultiQuery.',
                    code=400
                )
        else:
            _queries = {}
            _files = {}
            data = options
        # get the format: returns a valid MIME-Type string to use in DataOutput
        try:
            if 'queryformat' in params:
                _format = params['queryformat']
                del params['queryformat']
        except KeyError:
            pass
        # extracting params from FORMAT:
        try:
            _format, tpl = _format.split('=')
        except ValueError:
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
        if _format == 'csv':
            try:
                writer_options = options['_csv_options']
                del options['_csv_options']
            except (TypeError, KeyError):  # default options:
                writer_options = {
                    "delimiter": CSV_DEFAULT_DELIMITER,
                    "quoting": CSV_DEFAULT_QUOTING
                }
        try:
            writer_options = options['_output_options']
            del options['_output_options']
        except (TypeError, KeyError):
            pass
        try:
            del options['_csv_options']
        except (TypeError, KeyError):
            pass
        queryformat = self.format(request, params, _format)
        ## will be a downloadable resource
        download = params.pop('_download', False)
        filename = params.pop('_filename', None)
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
        principal = None
        if keyed:
            # The format options are gone: the rest is per-child conditions, never a result filter.
            keyed_conditions, data = options, {}
            principal = principal_from_session(request.get("user_session"))
            if principal is None:
                raise web.HTTPForbidden()

        def _validate_keyed_body(children: Mapping[str, Any]) -> None:
            """Refuse keyed conditions that do not target a loaded child alias."""
            for alias, conditions in keyed_conditions.items():
                if (
                    alias not in children
                    or not isinstance(conditions, dict)
                    or RESERVED_CONDITION_KEYS & conditions.keys()
                ):
                    raise web.HTTPBadRequest()

        ## Step 1: PBAC pre-flight (all-or-nothing) before thread fan-out.
        # Detect raw inline query: any non-slug, non-file/source query component.
        _has_raw = bool(
            not slug and not _queries and not _files and not _sources
        ) or bool(
            isinstance(options, dict) and options.get('query') and
            not _queries and not _files and not slug
        ) or _has_raw_child(_queries)
        file_checks = list((_files or {}).keys())
        if not slug and scoped_request(request):
            # Preserve the inline alias gate for sources without a stored definition.
            file_checks.extend(
                name for name, cfg in (_queries or {}).items() if isinstance(cfg, dict) and not cfg.get("slug")
            )
        await self._preflight_multiquery(
            request,
            # Name-only policies run here. Scoped checks use the loaded
            # parent above and the resolved child definitions before fan-out.
            slugs=[slug] if slug else list((_queries or {}).keys()),
            files=file_checks,
            has_raw_query=_has_raw,
            write_access=bool(
                not slug and isinstance(options, dict)
                and (
                    _output_step_names(options.get("Output")) & WRITE_DESTINATIONS
                    or any(_declares_hooks(cfg) for cfg in (_queries or {}).values())
                )
            ),
        )
        # Step 1b: Ownership preflight for tenant isolation.
        # Real stored slugs — the alias keys of `_queries` (the output
        # label each child result is keyed by) are NOT a stand-in for the
        # actual saved definition being referenced (AC-1 "check actual
        # saved child slugs, not output aliases"). A raw-SQL child (no
        # `slug` key) has no stored definition to own-check at all —
        # skipped here exactly like `_preflight_multiquery`'s own existing
        # "files/raw actions preserve existing behavior" convention.
        _owned_slugs = [slug] if slug else [
            cfg["slug"]
            for cfg in (_queries or {}).values()
            if isinstance(cfg, dict) and cfg.get("slug")
        ]
        await self._preflight_multiquery_owned(
            request,
            slugs=[] if scoped_request(request) else _owned_slugs,
            files=list((_files or {}).keys()),
            has_raw_query=_has_raw,
        )
        # With PBAC disabled no pre-flight has memoized the session yet; children still
        # need it for row filtering and credentials, as on the single-query route.
        _user_session = await self._get_user_session(request)

        # Owner-aware execution: TenantQueryHandler.query() stashes the
        # resolved tenant selector on request['qs_tenant'] before
        # delegating here (querysource/handlers/tenant.py); legacy v2/v3
        # callers never set it, so tenant stays None (MultiQS's own
        # default — AC-3, unchanged behavior for every non-tenant route).
        _tenant = request.get('qs_tenant')

        ## Step 1b: Running all Queries and Files on QueryObject
        qs = MultiQS(
            slug=slug,
            queries=_queries,
            files=_files,
            query=None if keyed else options,
            conditions=keyed_conditions if keyed else data,
            principal=principal,
            keyed_body_validator=_validate_keyed_body if keyed else None,
            authorize_children=functools.partial(self._authorize_children, request, selectors=options),
            user_session=_user_session,
            # The same app and session the single-query route resolves credentials from.
            credential_context=(request.app, _user_session) if _user_session is not None else None,
            identity_context=SourceIdentityContext.from_request(request, _user_session),
            tenant=_tenant,
            definition=request.get('qs_definition'),
            authorize=functools.partial(self._authorize_pipeline, request) if slug else None,
        )
        try:
            result, options = await qs.query()
        except web.HTTPException:
            # A PBAC denial from _authorize_pipeline keeps its own status (404).
            raise
        except DataNotFound as dnf:
            total_time = time.monotonic() - started_at
            _remote_queries_on_err = getattr(qs, '_remote_queries', [])
            if _remote_queries_on_err:
                self.logger.warning(
                    "MultiQuery DataNotFound after remote queries %s: %s",
                    _remote_queries_on_err,
                    dnf,
                )
            _err_headers = {
                'Content-Type': 'application/json',
                'X-Slug': slug,
                'X-Format': queryformat,
                'X-Total-Time': f'{total_time:.2f} seconds',
                'X-Error': str(dnf),
            }
            if _remote_queries_on_err:
                _err_headers['X-Remote-Queries'] = ','.join(_remote_queries_on_err)
            return self.NoData(
                message=str(dnf),
                headers=_err_headers,
            )
        except DelegatedIdentityError as die:
            raise self.Error(
                message=str(die),
                exception=die,
                code=409,
                detail={"provider": die.provider, "reason": die.reason, "link": die.link_url},
            ) from die
        except SlugNotFound as snf:
            raise self.Error(
                message="Slug Not Found",
                exception=snf,
                code=404
            ) from snf
        except ParserError as pe:
            raise self.Error(
                message="Error parsing Query Slug",
                exception=pe,
                code=400
            ) from pe
        except OutputError as oe:
            # FEAT-146: MultiQS is the single authoritative Output executor;
            # a raised OutputError means a destination failed. Map its
            # category to a differentiated HTTP status: data -> 422 (via
            # self.Error, a client/query_error category) and infra/unknown
            # -> 500 (via self.Except, the existing server-error responder —
            # self.Error() has no code=500 branch and would otherwise fall
            # through to 400). Both routes call build_error_payload, which
            # exposes the real OutputError detail in the body regardless of
            # `debug` (TASK-712). Placed BEFORE the broader
            # (QueryException, DriverError) branch since OutputError is
            # itself a QueryException subclass.
            trace = traceback.format_exc()
            self.logger.exception(oe, stack_info=True)
            # step_name is attacker-influenced (it's the Output step's dict
            # key straight from the request body — e.g. an unregistered
            # destination name echoed back by get_destination()'s error), so
            # it must be sanitized the same way header_detail is below.
            step = " ".join(
                str(getattr(oe, "step_name", None) or "Output").splitlines()
            )
            if getattr(oe, "category", None) == "data":
                err = self.Error(
                    message=str(oe),
                    exception=oe,
                    stacktrace=trace,
                    code=422,
                )
            else:
                err = self.Except(
                    message=str(oe),
                    exception=oe,
                    stacktrace=trace,
                    code=500,
                )
            # X-Output-Errors retained as supplementary detail (not the only
            # signal anymore — the status code + body now carry the failure).
            # HTTP header values may not contain embedded CR/LF (aiohttp
            # raises on write) — destination messages (e.g. TableOutput's
            # multi-line "Unconsumed column names" text) are collapsed to a
            # single line here; the full detail is still in the body.
            header_detail = " ".join(str(oe).splitlines())
            err.headers['X-Output-Errors'] = f"{step}: {header_detail}"
            raise err from oe
        except (UserFilterDenied, SemanticFieldDenied) as err:
            # FEAT-184: also placed BEFORE the broader (QueryException,
            # DriverError) branch, which would collapse it into a 402.
            if keyed:
                # A child denial reveals no information about the stored query
                # to an API-key caller, just like the other keyed denials.
                raise web.HTTPNotFound() from err
            raise self.Error(
                message=str(err),
                exception=err,
                code=403,
                detail={"code": "access_denied"},
            ) from err
        except TenantError as err:
            # Placed BEFORE the broader (QueryException, DriverError) branch
            # since TenantError IS a QueryException subclass — without this,
            # every ownership error (query_not_found=404,
            # tenant_store_unavailable=503, tenant_write_forbidden=403, ...)
            # was silently collapsed to the generic code=402 below. Preserve
            # the error's own stable machine code (spec §"New ownership
            # errors": "use the current error envelope for new codes").
            trace = traceback.format_exc()
            _remote_queries_on_err = getattr(qs, '_remote_queries', [])
            if _remote_queries_on_err:
                self.logger.warning(
                    "MultiQuery ownership error after remote queries %s: %s",
                    _remote_queries_on_err,
                    err,
                )
            raise self.Error(
                message=str(err),
                exception=err,
                stacktrace=trace,
                code=err.code
            ) from err
        except (QueryException, DriverError) as qe:
            if keyed and isinstance(qe, QueryAccessDenied):
                # Owner and child denials of a keyed run look like any other denial. Other
                # callers keep the generic error below.
                raise web.HTTPNotFound() from qe
            trace = traceback.format_exc()
            _remote_queries_on_err = getattr(qs, '_remote_queries', [])
            if _remote_queries_on_err:
                self.logger.warning(
                    "MultiQuery error after remote queries %s: %s",
                    _remote_queries_on_err,
                    qe,
                )
            self.logger.exception(qe, stack_info=True)
            raise self.Error(
                message="Query Error",
                exception=qe,
                stacktrace=trace,
                code=402
            ) from qe
        except Exception as ex:
            trace = traceback.format_exc()
            _remote_queries_on_err = getattr(qs, '_remote_queries', [])
            if _remote_queries_on_err:
                self.logger.warning(
                    "MultiQuery unexpected error after remote queries %s: %s",
                    _remote_queries_on_err,
                    ex,
                )
            self.logger.exception(ex, stack_info=True)
            raise self.Except(
                message=f"Unknown Error on Query: {ex!s}",
                exception=ex,
                stacktrace=trace,
            ) from ex

        ### Step 2: Check if result is empty or is a dictionary of dataframes:
        if result is None:
            raise self.Error(
                message="Empty Result",
                code=404
            )
        # Step 3: reduce to one single Dataframe:
        if isinstance(result, dict) and len(result) == 1:
            # TODO: making a melt or concat of all dataframes
            result = list(result.values())[0]
        ### Step 4: applying some Filter or GroupBy Transformations:
        # remove the grouping option from data, rest, is passed to filter:
        try:
            _grouping = data.pop('grouping', None)
        except (AttributeError, TypeError):
            _grouping = None
        # MultiQuery-specific keys are processed by MultiQS (or come from a
        # saved slug echoed back as body) and must NOT be treated as inline
        # filter conditions.
        if isinstance(data, dict):
            for _mq_key in (
                'queries', 'files',
                'Info', 'Join', 'Concat', 'Melt', 'Merge',
                'Transform', 'Filter', 'GroupBy', 'Output', 'Processors',
            ):
                data.pop(_mq_key, None)
        if data:  # already have information to be passed to data
            _filter = {}
            try:
                ## making Join of Data
                _filter = data.pop('filter', {})
                if not _filter:
                    f = data.pop('where_cond', {})
                    if f:
                        _filter['filter'] = f
                if data:
                    ft = {
                        "filter": {
                            **data
                        }
                    }
                    _filter = {**_filter, **ft}
                if _filter:
                    f = Filter(data=result, **_filter)
                    result = await f.run()
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error on Filtering: {ex!s}",
                    exception=ex
                ) from ex
        if _grouping:
            try:
                ## Group By of Data:
                groupby = GroupBy(data=result, **_grouping)
                result = await groupby.run()
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error on GroupBy: {ex!s}",
                    exception=ex
                ) from ex
        ### Step 5: Passing result to TableOutput
        if isinstance(result, str):
            return self.response(
                result,
                headers={
                    'X-Slug': str(slug),
                    'X-Total-Time': f'{total_time:.2f} seconds',
                }
            )
        # FEAT-146: Output is now executed exactly once, solely by
        # MultiQS.query() above (single authoritative Output executor). A
        # failed destination raises OutputError there and is mapped to a
        # 422/500 response in the `except OutputError` branch — there is no
        # longer a duplicate Output loop here.
        ### Step 6: passing Result to DataOutput
        try:
            if result is None or isinstance(result, DataFrame) and result.empty:
                raise DataNotFound(
                    message="Empty Result",
                    code=404
                )
            if self.no_return:
                return self.response(
                    headers={
                        'X-Total-Time': f'{total_time:.2f} seconds',
                    },
                    status=204
                )
            output = DataOutput(
                request,
                query=result,
                ctype=queryformat,
                slug=slug,
                **output_args
            )
            total_time = time.monotonic() - started_at
            response = await output.response()
            # Add X-Remote-Queries header if any queries ran remotely (FEAT-101).
            remote_queries = getattr(qs, '_remote_queries', [])
            if remote_queries:
                response.headers['X-Remote-Queries'] = ','.join(remote_queries)
            return response
        except (DataNotFound) as ex:
            return self.NoData(
                message="No Data was Found",
                headers={
                    'Content-Type': 'application/json',
                    'X-Slug': slug,
                    'X-Format': queryformat,
                    'X-Total-Time': f'{total_time:.2f} seconds',
                    'X-Error': str(ex),
                },
            )
        except (DriverError) as err:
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
