import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from importlib import import_module
from typing import TYPE_CHECKING, Any, Optional

from aiohttp import web
from asyncdb.exceptions import NoDataFound

from ... import conf
from ...auth.user_filter import session_userinfo
from ...conf import QWORKER_HOST, QWORKER_PORT, QWORKER_TIMEOUT, QWORKER_WORKERS
from ...exceptions import (
    DataNotFound,
    DriverError,
    OutputError,
    ParserError,
    QueryAccessDenied,
    QueryException,
    SlugNotFound,
    UserFilterDenied,
)
from ...interfaces.source_hooks import (
    HOOK_KEYS,
    GuardedSQLError,
    SourceHooks,
    build_hooks,
    pop_hooks,
)
from ...ownership_logging import ownership_fields
from ...semantic.exceptions import SemanticFieldDenied
from ...semantic.governance import principal_from_session
from ...tenant_errors import TenantError
from ..base import BaseQuery
from .operators.filter import Filter
from .sources import SOURCE_REGISTRY, FileSource, ThreadQuery
from .sources.executors import RemoteConfig
from .transformations import (
    GoogleMaps,
)

if TYPE_CHECKING:
    from ...auth.identity_tokens import SourceIdentityContext
    from ...auth.principal import QSPrincipal
    from ...tenants import LoadedDefinition, QueryStore, TenantRegistry

# FEAT-150: with a principal, these TenantError codes (and SlugNotFound for
# the parent slug) collapse into QueryAccessDenied so "missing" and "denied"
# look identical.
_COLLAPSED_OWNER_ERRORS = frozenset({"query_not_found", "tenant_not_available"})

# Best-effort data-vs-infra classification for MultiQuery Output/destination
# failures (FEAT-146). Deliberately small and centralized so it can be
# refined later (spec §8: precise classifier is an open question). Matches
# on the underlying (chained) exception's class name rather than importing
# a specific driver's exception module, so this stays dependency-light and
# works across destinations. Defaults to ``None`` (-> HTTP 500 downstream)
# when unrecognized, to avoid masking infrastructure issues as client errors.
_DATA_ERROR_TYPES = frozenset({"IntegrityError", "DataError", "ProgrammingError"})
_INFRA_ERROR_TYPES = frozenset({
    "OperationalError", "InterfaceError", "TimeoutError", "ConnectionError"
})


# FEAT-157: raw ``queries`` drivers whose sources may declare pre/post-hooks.
PG_HOOK_DRIVERS: frozenset[str] = frozenset({"pg", "postgres", "postgresql"})
_HOOKS_LOCATION_ERROR = "hooks are only supported on PostgreSQL 'queries' entries"


def _declares_hooks(cfg: object) -> bool:
    """True when a source entry dict carries a ``pre-hook`` or ``post-hook`` key."""
    return isinstance(cfg, dict) and any(key in cfg for key in HOOK_KEYS)


def _has_raw_child(queries: object) -> bool:
    """Tell whether any pipeline entry carries inline SQL instead of a stored slug.

    Args:
        queries: The ``queries`` mapping of a pipeline; other types count as empty.

    Returns:
        True when at least one entry has ``query`` and no ``slug``.
    """
    return isinstance(queries, dict) and any(
        isinstance(cfg, dict) and "query" in cfg and not cfg.get("slug")
        for cfg in queries.values()
    )


#: Keys that decide which query runs, where and as whom. Only the pipeline entry may set them.
RESERVED_CONDITION_KEYS: frozenset[str] = frozenset(
    {"slug", "tenant", "query", "driver", "datasource", "remote", "worker", *HOOK_KEYS}
)


def _reject_reserved_conditions(name: str, conditions: object) -> None:
    """Refuse request conditions that would redefine a pipeline entry.

    Args:
        name: The entry alias, used in the error message.
        conditions: The request conditions for that entry; non-dict values are ignored.

    Raises:
        DriverError: When any reserved key is present.
    """
    if not isinstance(conditions, dict):
        return
    reserved = sorted(RESERVED_CONDITION_KEYS & conditions.keys())
    if reserved:
        raise DriverError(f"{name}: {', '.join(reserved)} cannot be passed as request conditions")


def classify_output_error(exc: BaseException) -> str | None:
    """Classify a destination failure as ``"data"`` or ``"infra"``.

    Inspects the chained cause (``exc.__cause__``) when present, since
    destinations typically wrap the real driver exception via
    ``raise OutputError(...) from err``. Returns ``None`` when the
    exception type is not recognized.
    """
    cause = exc.__cause__ if exc.__cause__ is not None else exc
    type_name = type(cause).__name__
    if type_name in _DATA_ERROR_TYPES:
        return "data"
    if type_name in _INFRA_ERROR_TYPES:
        return "infra"
    return None


# FEAT-155: Output step names that modify data on the full-access DB* connection.
# A MultiQuery using any of them requires ``datasource:use`` on ``pg_admin``
# (FEAT-091) at pre-flight. FEAT-156 added "ExecuteSQL".
WRITE_DESTINATIONS: frozenset[str] = frozenset({"TableDelete", "ExecuteSQL"})


def _output_step_names(output: object) -> set[str]:
    """Return the step names of an ``Output`` list (``[{name: cfg}, …]``); ignore malformed entries.

    Args:
        output: The raw ``Output`` option (normally a list of single-key dicts).

    Returns:
        The set of step names; empty when ``output`` is not a list/tuple.
    """
    if not isinstance(output, (list, tuple)):
        return set()
    return {
        name
        for step in output
        if isinstance(step, dict)
        for name in step
        if isinstance(name, str)
    }


# FEAT-160: source-hook keys that run SQL with the full-access DB* connection.
# FEAT-160 name kept as an alias of FEAT-157's canonical ``HOOK_KEYS`` (single source of truth).
SOURCE_HOOK_KEYS: tuple[str, str] = HOOK_KEYS


def _as_mapping(value: object) -> Mapping[str, Any] | None:
    """Return ``value`` as a mapping: a mapping as-is, a JSON-object string parsed.

    Args:
        value: A mapping, a JSON string, or anything else.

    Returns:
        The mapping, or ``None`` for malformed JSON, non-object JSON and other types.
    """
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return None
        return parsed if isinstance(parsed, Mapping) else None
    return None


def pipeline_requires_write_grant(pipeline: object) -> bool:
    """Tell whether a MultiQuery pipeline can write with the DB* credentials.

    Args:
        pipeline: The parsed MultiQuery payload (``{"queries": …, "Output": […]}``).

    Returns:
        True when ``Output`` uses a ``WRITE_DESTINATIONS`` step or any ``queries``
        entry declares a ``SOURCE_HOOK_KEYS`` key; False otherwise, including for
        malformed shapes.
    """
    if not isinstance(pipeline, Mapping):
        return False
    if _output_step_names(pipeline.get("Output")) & WRITE_DESTINATIONS:
        return True
    queries = pipeline.get("queries")
    if not isinstance(queries, Mapping):
        return False
    return any(
        isinstance(entry, Mapping) and any(key in entry for key in SOURCE_HOOK_KEYS)
        for entry in queries.values()
    )


#: Output steps that send data outside the databases (need ``slug:multi_export``).
EXPORT_DESTINATIONS: frozenset[str] = frozenset({"ToS3", "ToSharepoint"})

#: Output steps that write to a database or DWH (need ``slug:multi_write``).
KEYED_WRITE_DESTINATIONS: frozenset[str] = WRITE_DESTINATIONS | frozenset(
    {"Table", "TableOutput", "tableOutput", "DWH"}
)

#: Transform steps that run in-process on the DataFrame (no capability needed).
LOCAL_TRANSFORMS: frozenset[str] = frozenset(
    {
        "correlation",
        "crosstab",
        "DropCols",
        "FilterCols",
        "Forecast",
        "Map",
        "NormalizeColumns",
        "pivot",
        "PluckCols",
        "tDiff",
        "tExplode",
        "tOrder",
        "tPandas",
    }
)


def _pipeline_step_names(options: Mapping[str, Any], option: str) -> list[str]:
    """Return the step names of ``options[option]``, refusing any shape that cannot be classified.

    Args:
        options: The pipeline options.
        option: ``"Output"`` or ``"Transform"``.

    Returns:
        Every step name; empty when the option is absent.

    Raises:
        ValueError: The option is not a list of mappings.
    """
    if option not in options:
        return []
    steps = options[option]
    if not isinstance(steps, (list, tuple)) or not all(isinstance(step, Mapping) for step in steps):
        raise ValueError(f"malformed {option}: expected a list of steps")
    return [name for step in steps for name in step]


def pipeline_capabilities(
    queries: Mapping[str, Any],
    files: Mapping[str, Any],
    sources: Sequence[Mapping[str, Any]],
    options: Mapping[str, Any],
) -> frozenset[str]:
    """Return the capability actions a loaded MultiQuery pipeline needs for an API key.

    Always includes ``slug:multi_execute``. Adds ``slug:multi_source`` for any file or source,
    ``slug:multi_raw`` for a child with ``query`` and no ``slug``, ``slug:multi_remote`` for a child
    with a truthy ``remote``, ``slug:multi_write`` for a KEYED_WRITE_DESTINATIONS Output step or a child
    that declares hooks (_declares_hooks), and ``slug:multi_export`` for an EXPORT_DESTINATIONS Output
    step or a ``GoogleMaps`` transform. Raw and remote actions are classified so the caller can refuse
    them in Phase 1.

    Args:
        queries: The pipeline ``queries`` mapping (alias -> entry).
        files: The pipeline ``files`` mapping.
        sources: The normalized ``sources`` list (``[{source_type: config}, …]``).
        options: The remaining pipeline options (``Transform``, ``Output``, …).

    Returns:
        The set of ``slug:multi_*`` action names.

    Raises:
        ValueError: For an Output step outside EXPORT_DESTINATIONS | KEYED_WRITE_DESTINATIONS, a source
            type outside SOURCE_REGISTRY, a Transform name outside LOCAL_TRANSFORMS | {"GoogleMaps"}, a
            child entry that is not a dict, or a malformed ``Output`` / ``Transform`` value. The
            message names the step, never its configuration.
    """
    needed = {"slug:multi_execute"}
    if files or sources:
        needed.add("slug:multi_source")

    for source in sources:
        if not isinstance(source, Mapping):
            raise ValueError("malformed source entry")
        for source_type in source:
            if source_type not in SOURCE_REGISTRY:
                raise ValueError(f"unknown source type: {source_type}")

    for alias, entry in queries.items():
        if not isinstance(entry, dict):
            raise ValueError(f"malformed query entry: {alias}")
        if "query" in entry and not entry.get("slug"):
            needed.add("slug:multi_raw")
        if entry.get("remote"):
            needed.add("slug:multi_remote")
        if _declares_hooks(entry):
            needed.add("slug:multi_write")

    for name in _pipeline_step_names(options, "Output"):
        if name in EXPORT_DESTINATIONS:
            needed.add("slug:multi_export")
        elif name in KEYED_WRITE_DESTINATIONS:
            needed.add("slug:multi_write")
        else:
            raise ValueError(f"unknown Output step: {name}")

    for name in _pipeline_step_names(options, "Transform"):
        if name == "GoogleMaps":
            needed.add("slug:multi_export")
        elif name not in LOCAL_TRANSFORMS:
            raise ValueError(f"unknown transform: {name}")

    return frozenset(needed)


def definition_requires_scheduler_grant(definition: Mapping[str, Any]) -> bool:
    """Tell whether saving/syncing this definition needs ``datasource:use`` on ``pg_admin``.

    Args:
        definition: A definition row or merged change with ``provider``,
            ``attributes`` (mapping or JSON string) and ``query_raw`` (JSON string
            or mapping).

    Returns:
        True only for a ``provider == "multi"`` definition with a truthy
        ``attributes.scheduler`` whose ``query_raw`` pipeline is write-capable.
        A non-empty ``query_raw`` that ``json.loads`` cannot turn into an object
        also returns True (fail closed): the runtime decodes ``query_raw`` with a
        different decoder, so an unparseable payload here could still run write
        steps there. An empty/missing ``query_raw`` returns False.
    """
    if not isinstance(definition, Mapping) or definition.get("provider") != "multi":
        return False
    attributes = _as_mapping(definition.get("attributes"))
    if not attributes or not attributes.get("scheduler"):
        return False
    raw = definition.get("query_raw")
    pipeline = _as_mapping(raw)
    if pipeline is None:
        # Fail closed on a scheduled multi whose pipeline we cannot inspect.
        return isinstance(raw, str) and bool(raw.strip())
    return pipeline_requires_write_grant(pipeline)


def get_operator_module(clsname: str):
    """
    Get an Operator Module
    """
    try:
        clsobj = import_module(
            f'.operators.{clsname}',
            package=__package__
        )
        return getattr(clsobj, clsname)
    except ImportError as exc:
        raise ImportError(
            f"Error importing an Operator {clsname}: {exc}"
        ) from exc


def get_transform_module(clsname: str):
    """
    Get a Transformation Module
    """
    try:
        clsobj = import_module(
            f'.transformations.{clsname}',
            package=__package__
        )
        return getattr(clsobj, clsname)
    except ImportError as exc:
        raise ImportError(
            f"Error importing {clsname}: {exc}"
        ) from exc


class MultiQS(BaseQuery):
    """
    MultiQS.

    Query multiple data-origins or files in QuerySource.
    """
    def __init__(
            self,
            slug: str = None,
            queries: list | None = None,
            files: list | None = None,
            query: dict | None = None,
            conditions: dict = None,
            request: web.Request = None,
            loop: asyncio.AbstractEventLoop = None,
            user_session: object | None = None,
            *,
            tenant: str | None = None,
            definition: "LoadedDefinition | None" = None,
            principal: "QSPrincipal | None" = None,
            identity_context: "SourceIdentityContext | None" = None,
            credential_context: tuple | None = None,
            keyed_body_validator: "Callable[[Mapping[str, Any]], None] | None" = None,
            authorize: "Callable[[dict, dict, list, dict], Awaitable[None]] | None" = None,
            authorize_children: "Callable[[Mapping[str, LoadedDefinition], Mapping[str, Any]], Awaitable[None]] | None" = None,
            **kwargs
    ):
        super().__init__(
            slug=slug,
            conditions=conditions,
            request=request,
            loop=loop,
            tenant=tenant,
            definition=definition,
            principal=principal,
            **kwargs
        )
        # creates the Result Queue:
        self._queue = asyncio.Queue()
        if self.slug is not None:
            # extracting JSON from the Slug Table:
            self._type = 'slug'
        # queries and files:
        self._queries = queries
        self._files = files
        # Query Options:
        self._options: dict = query or {}
        # return all dataframes
        self._return_all: bool = kwargs.get('return_all', False)
        if query:
            ## Getting data from Queries or Files
            self._queries = query.pop('queries', {})
            self._files = query.pop('files', {})
            raw_sources = query.pop('sources', [])
            self._sources = self._normalize_sources(raw_sources)
        else:
            self._sources = []
        if not (self.slug or self._queries or self._files or self._sources):
            # Check if both are effectively empty
            raise DriverError(
                
                    'Invalid Options passed to MultiQuery. '
                    'Slug, Queries, Files and Sources are all empty.'
                
            )
        # PBAC: store user session for downstream driver credential resolution (TASK-637).
        self._user_session = user_session
        # FEAT-159: delegated-credential context resolved by sources' prepare() on this loop.
        self._identity_context = identity_context
        # Children carry no request: ``(app, session)`` picks their database credentials.
        self._credential_context = credential_context
        # Awaited with the loaded (queries, files, sources, options) before any source starts;
        # it raises to refuse the whole run. The HTTP handler sets it for stored slugs.
        self._authorize = authorize
        # Keyed HTTP runs only: called with the loaded child mapping before any owner check.
        self._keyed_body_validator = keyed_body_validator
        # HTTP runs: awaited with loaded child definitions and raw child configuration before any source starts.
        self._authorize_children = authorize_children
        # FEAT-101: track names of queries dispatched to remote qworker.
        self._remote_queries: list = []

    @staticmethod
    def _expand_dotted_keys(cfg: dict) -> dict:
        """Expand dot-notation keys into nested dicts.

        Frontend sends ``{"source.file_id": {"file_id": 123}}`` instead of
        ``{"source": {"file_id": 123}}``.  For each dotted key, the parent
        segment becomes the top-level key and the value (a dict) is merged in.
        Multiple dotted keys sharing the same parent are merged together.
        """
        expanded = {}
        for key, value in cfg.items():
            if '.' in key:
                parent = key.split('.')[0]
                if isinstance(value, dict):
                    existing = expanded.get(parent, {})
                    expanded[parent] = {**existing, **value}
                else:
                    expanded[key] = value
            else:
                expanded[key] = value
        return expanded

    @staticmethod
    def _normalize_sources(raw) -> list:
        """Normalize the ``sources`` payload to the internal list format.

        Accepts two shapes:

        * **List** (canonical internal format)::

            [{"SmartSheetSource": {"credentials": {...}, "source": {...}}}]

        * **Dict** (frontend convenience format)::

            {"alias": {"type": "SmartSheetSource", "source.file_id": {"file_id": 123}}}

          Each entry's ``type`` field is extracted as the source-type key.
          Dot-notation keys (e.g. ``source.file_id``) are expanded into nested
          dicts via ``_expand_dotted_keys``.
        """
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict):
            normalized = []
            for _alias, cfg in raw.items():
                cfg = dict(cfg)
                source_type = cfg.pop('type', _alias)
                cfg = MultiQS._expand_dotted_keys(cfg)
                normalized.append({source_type: cfg})
            return normalized
        return []

    @staticmethod
    def resolve_child_owner(
        query_cfg: dict,
        parent_tenant: "str | None",
        registry: "TenantRegistry",
    ) -> "tuple[str | None, QueryStore]":
        """Resolve a saved child's owner selector and store.

        Args:
            query_cfg: The child's config from the ``queries`` mapping.
            parent_tenant: The parent MultiQS tenant selector.
            registry: Tenant registry used to resolve the store.

        Returns:
            ``(tenant_selector, store)``: an explicit ``tenant`` key wins, including an
            explicit ``None`` (legacy store); a missing key inherits ``parent_tenant``.
        """
        if "tenant" in query_cfg:
            child_tenant = query_cfg.get("tenant")
        else:
            child_tenant = parent_tenant
        return child_tenant, registry.resolve(child_tenant)
    def _hooks_target_same_database(self) -> bool:
        """True when hooks (``DB*``) and ``db``/``pg`` reads (``PG_*``) hit the same database."""
        hook_target = (str(conf.DBHOST), str(conf.DBPORT), str(conf.DBNAME))
        read_target = (str(conf.PG_HOST), str(conf.PG_PORT), str(conf.PG_DATABASE))
        return hook_target == read_target

    def _validate_source_hooks(
        self,
        name: str,
        query: dict,
        definition: "LoadedDefinition | None",
        pre: object,
        post: object,
    ) -> "SourceHooks | None":
        """Apply spec §2 validation 2-4 for one ``queries`` entry.

        Args:
            name: The entry alias (DataFrame name).
            query: The merged entry (hook keys already popped).
            definition: The preloaded slug definition (``None`` for raw children).
            pre: Raw ``pre-hook`` value, or ``None``.
            post: Raw ``post-hook`` value, or ``None``.

        Returns:
            ``None`` when no hook is declared, else the guard-approved hooks.

        Raises:
            DriverError: unsupported provider/driver, DB mismatch, or guard rejection.
        """
        if pre is None and post is None:
            return None
        if "slug" in query:
            provider = None
            dialect = None
            if definition is not None:
                provider = getattr(definition.runtime, "provider", None) or "db"
                try:
                    dialect = getattr(self.load_provider(provider), "sql_hooks_dialect", None)
                except QueryException:
                    dialect = None
            supported = dialect == "postgres"
            target = provider
        else:
            target = str(query.get("driver") or "").lower()
            supported = target in PG_HOOK_DRIVERS and "datasource" not in query
            if "datasource" in query:
                target = f"datasource {query.get('datasource')!r}"
        if not supported:
            raise DriverError(
                f"{name}: hooks are not supported for provider/driver {target!r}"
            )
        if not self._hooks_target_same_database():
            raise DriverError(
                f"{name}: hooks run on DB* credentials but DB* and PG_* point at "
                "different databases; refusing to run them"
            )
        try:
            return build_hooks(pre, post)
        except GuardedSQLError as err:
            raise DriverError(f"{name}: {err}") from err

    def _child_claims(self, principal: "QSPrincipal | None") -> dict[str, Any]:
        """Return the session claims of ``principal``, or ``{}`` when they describe somebody else.

        Args:
            principal: The identity a child runs as.

        Returns:
            The raw session userinfo when its ``user_id`` is the principal's, else ``{}``.
        """
        if principal is None or principal.is_authz:
            return {}
        claims = session_userinfo(self._user_session)
        return claims if str(claims.get("user_id")) == str(principal.user_id) else {}

    async def _preflight_principal(self, *, defer_stored: bool = False) -> None:
        """With a principal: enforce slug:execute for every stored child slug in self._queries,
        slug:execute for every self._files entry, and raw_query:execute once when any child
        carries an inline 'query'. Any deny raises QueryAccessDenied before any child runs.
        No-op when self._principal is None.
        """
        if self._principal is None:
            return
        from ...auth._resource_types import ResourceType
        from ...auth.enforcement import enforce_principal

        has_raw_child = False
        for query_cfg in (self._queries or {}).values():
            child_slug = query_cfg.get("slug")
            if child_slug:
                if defer_stored:
                    continue
                await enforce_principal(
                    self._principal, ResourceType.SLUG, child_slug, "slug:execute",
                    tenant=self._tenant_selector, logger=self._logger,
                )
            elif "query" in query_cfg:
                has_raw_child = True

        # self._files is a dict keyed by file name/alias (see the dispatch
        # loop's `for name, file in self._files.items()`); the key is the
        # file's identifying name, checked the same way handlers check a
        # slug name.
        for file_name in (self._files or {}):
            await enforce_principal(
                self._principal, ResourceType.SLUG, file_name, "slug:execute",
                tenant=self._tenant_selector, logger=self._logger,
            )

        # FEAT-155: a write-capable Output step needs the admin-datasource grant.
        if _output_step_names((self._options or {}).get("Output")) & WRITE_DESTINATIONS:
            await enforce_principal(
                self._principal, ResourceType.DATASOURCE, "pg_admin", "datasource:use",
                tenant=self._tenant_selector, logger=self._logger,
            )

        # FEAT-157: pre/post-hooks run with full-access DB* credentials.
        if any(_declares_hooks(cfg) for cfg in (self._queries or {}).values()):
            await enforce_principal(
                self._principal, ResourceType.DATASOURCE, "pg_admin", "datasource:use",
                tenant=self._tenant_selector, logger=self._logger,
            )

        if has_raw_child:
            await enforce_principal(
                self._principal, ResourceType.RAW_QUERY, "raw_query", "raw_query:execute",
                tenant=self._tenant_selector, logger=self._logger,
            )

    async def query(self):
        """Deep-copy pipeline config; resolve stored children to parent/explicit owner before dispatch; preserve output aliases and preflight real identities."""
        import copy

        from querysource.tenants import LoadedDefinition, QueryIdentity

        # Definitions already read by this request, handed to each child thread so its
        # QueryObject does not re-read them over a fresh, loop-local connection.
        top_definition: LoadedDefinition | None = None
        child_definitions: dict[str, LoadedDefinition] = {}

        # Deep-copy pipeline config to avoid mutating input config
        self._queries = copy.deepcopy(self._queries)
        self._files = copy.deepcopy(self._files)
        self._sources = copy.deepcopy(self._sources)
        self._options = copy.deepcopy(self._options)

        from ...auth._resource_types import ResourceType
        from ...auth.enforcement import enforce_principal, scoped_principal
        from ...auth.query_scope import QueryScope

        scoped = self._principal is not None and scoped_principal()
        root_scope = None
        tasks = {}
        if self.slug:
            # This top-level lookup resolves the MultiQS's OWN stored slug
            # (the pipeline definition itself), so it must use the same
            # tenant selector this MultiQS instance was constructed with —
            # without `tenant=`, get_slug() always resolved against the
            # default/legacy store regardless of the tenant this MultiQS
            # was built for, so a stored pipeline saved under a tenant
            # schema was never found (or worse, a same-named legacy
            # pipeline executed instead).
            if self._principal is not None and self._keyed_body_validator is None and not scoped:
                await enforce_principal(
                    self._principal, ResourceType.SLUG, self.slug, "slug:execute",
                    tenant=self._tenant_selector, logger=self._logger,
                )
            preloaded = self._preloaded_definition
            if preloaded is not None and preloaded.identity.slug == self.slug:
                # FEAT-151: reuse the definition the tenant dispatcher loaded.
                query = preloaded.runtime
                self._definition_identity = preloaded.identity
                self._definition_revision = preloaded.revision
                top_definition = preloaded
            else:
                # get_query_slug (interfaces/connections.py) stashes
                # _definition_identity/_definition_revision on self before
                # returning, mirroring the preloaded branch above.
                try:
                    query = await self.get_slug(slug=self.slug, tenant=self._tenant_selector)
                except (SlugNotFound, TenantError) as ex:
                    if self._principal is not None and (
                        isinstance(ex, SlugNotFound) or ex.error_code in _COLLAPSED_OWNER_ERRORS
                    ):
                        raise QueryAccessDenied() from ex
                    raise
                if self._definition_identity is not None and self._definition_revision is not None:
                    top_definition = LoadedDefinition(
                        identity=self._definition_identity,
                        runtime=query,
                        revision=self._definition_revision,
                    )
            if scoped:
                if top_definition is None:
                    raise QueryAccessDenied()
                root_scope = QueryScope.from_definition(top_definition)
                if self._tenant_selector is not None and root_scope.tenant != self._tenant_selector:
                    raise QueryAccessDenied()
                if not root_scope.matches(self._conditions or {}):
                    raise QueryAccessDenied()
            if scoped and self._keyed_body_validator is None:
                await enforce_principal(
                    self._principal, ResourceType.SLUG, self.slug, "slug:execute",
                    tenant=self._tenant_selector, scope=root_scope, logger=self._logger,
                )
            slug_data = None
            query_raw = getattr(query, 'query_raw', None) or ''
            if isinstance(query_raw, str) and query_raw.strip():
                try:
                    slug_data = self._encoder.load(query_raw)
                except Exception:
                    # query_raw is not a multi-query JSON payload
                    # (e.g. plain SQL) — fall back to single-query mode.
                    slug_data = None
            if isinstance(slug_data, dict) and (
                'queries' in slug_data or 'files' in slug_data or 'sources' in slug_data
            ):
                self._options = slug_data
                self._queries = slug_data.pop('queries', {})
                self._files = slug_data.pop('files', {})
                # Normalize sources exactly like the inline (__init__) path does
                # (see line ~98). Without this, a slug whose `sources` is the
                # dict convenience form ({"alias": {"type": ...}}) is left as a
                # raw dict, and the dispatch loop's `for entry in self._sources:
                # for source_type, config in entry.items()` iterates the dict's
                # string keys, raising "'str' object has no attribute 'items'".
                self._sources = self._normalize_sources(
                    slug_data.pop('sources', [])
                )
                # TODO: making replacements based on POST data.
            else:
                # Single-query slug: wrap it for the multi-query executor
                # so the provider layer handles it like the v2 endpoint.
                if self._keyed_body_validator is not None:
                    # Keyed conditions stay keyed by alias: the dispatch loop pops them per child.
                    self._queries = {self.slug: {"slug": self.slug}}
                else:
                    slug_conditions = (
                        dict(self._conditions)
                        if isinstance(self._conditions, dict)
                        else {}
                    )
                    _reject_reserved_conditions(self.slug, slug_conditions)
                    self._queries = {
                        self.slug: {"slug": self.slug, **slug_conditions}
                    }
                    if isinstance(self._conditions, dict):
                        self._conditions.clear()
                self._options = {}
                # A slug request never takes files or sources from the body.
                self._files = {}
                self._sources = []

        if self._keyed_body_validator is not None:
            # Keyed order: body, then key decision, then the owner ceiling.
            self._keyed_body_validator(self._queries or {})
            if self._authorize is not None:
                await self._authorize(
                    self._queries or {}, self._files or {}, self._sources or [], self._options or {}
                )
            # The parent check skipped above for keyed runs.
            if self.slug and self._principal is not None:
                await enforce_principal(
                    self._principal, ResourceType.SLUG, self.slug, "slug:execute",
                    tenant=self._tenant_selector, logger=self._logger,
                    scope=root_scope,
                )
            await self._preflight_principal(defer_stored=scoped)
        else:
            await self._preflight_principal(defer_stored=scoped)
            if self._authorize is not None:
                # Same objects that run below: nothing is re-read between check and use.
                await self._authorize(
                    self._queries or {}, self._files or {}, self._sources or [], self._options or {}
                )

        # Cheap request-shape guardrail runs before any DB-backed preflight
        # work: a request with too many sources must fail fast on a local
        # length check, not after N sequential repo.get() round trips.
        total_sources = (
            len(self._queries or {})
            + len(self._files or {})
            + len(self._sources or [])
        )
        if total_sources > conf.MULTIQS_MAX_SOURCES_PER_REQUEST:
            raise self.Error(
                message=(
                    "Too many MultiQS sources in a single request "
                    f"({total_sources}). Maximum allowed is "
                    f"{conf.MULTIQS_MAX_SOURCES_PER_REQUEST}."
                ),
            )

        # Preflight policy checks on resolved references before a known batch
        # starts. Only touch the definition repository (which opens a real DB
        # connection) when there is at least one stored query to preflight —
        # file-only/source-only pipelines (self._queries empty) must not pay
        # for, or depend on, tenant registry availability.
        resolved_stores = {}
        if self._queries:
            repo = await self.get_definition_repository()
            for name, query_cfg in list(self._queries.items()):
                # Keep alias separate from stored slug.
                child_slug = query_cfg.get("slug")
                if not child_slug:
                    if "query" in query_cfg:
                        # Raw inline query child (QueryObject's own 'query'
                        # type — obj.py: `elif 'query' in query:`). There is
                        # no stored definition to own-check here — files and
                        # raw actions preserve existing behavior (no
                        # ownership check), the same convention
                        # _preflight_multiquery_owned already documents for
                        # its own files/has_raw_query parameters. Rejecting
                        # this unconditionally broke every still-documented
                        # raw-SQL multi-query child (spec: `has_raw_query`
                        # is a first-class, still-supported case).
                        continue
                    # Genuinely malformed: neither a stored slug nor a raw
                    # inline query — existing fail-fast behavior preserved.
                    raise DriverError(
                        f"Query {name!r} is missing a 'slug' key."
                    )

                # Resolve child tenant selector:
                # Apply parent inheritance and explicit tenant/null overrides to saved queries.
                # "tenant" key in query_cfg can be:
                # - explicit string (e.g. "tenant2")
                # - explicit None (explicit-null override)
                # - missing (inherits parent)
                try:
                    _child_tenant, child_store = self.resolve_child_owner(
                        query_cfg, self._tenant_selector, repo.registry
                    )
                except TenantError as ex:
                    if self._principal is not None and ex.error_code in _COLLAPSED_OWNER_ERRORS:
                        raise QueryAccessDenied() from ex
                    raise self.Error(
                        message=f"Preflight policy check failed for query {name!r} (slug={child_slug!r}): {ex}",
                        exception=ex
                    ) from ex
                resolved_stores[name] = child_store

                # Preflight policy check: verify the definition exists in the resolved store
                try:
                    ident = QueryIdentity(store=child_store, slug=child_slug)
                    if top_definition is not None and ident == top_definition.identity:
                        # A single-query slug wrapped as its own child: already loaded above.
                        child_definitions[name] = top_definition
                    else:
                        child_definitions[name] = await repo.get(ident)
                except TenantError as ex:
                    if self._principal is not None and ex.error_code in _COLLAPSED_OWNER_ERRORS:
                        raise QueryAccessDenied() from ex
                    raise self.Error(
                        message=f"Preflight policy check failed for query {name!r} (slug={child_slug!r}): {ex}",
                        exception=ex
                    ) from ex
                except Exception as ex:
                    raise self.Error(
                        message=f"Preflight policy check failed for query {name!r} (slug={child_slug!r}): {ex}",
                        exception=ex
                    ) from ex

        if scoped:
            for name, definition in child_definitions.items():
                identity = QueryIdentity(resolved_stores[name], self._queries[name]["slug"])
                if definition.identity != identity:
                    raise QueryAccessDenied()
                scope = QueryScope.from_definition(definition)
                values = (self._conditions or {}).get(name)
                if isinstance(values, dict) and not scope.matches(values):
                    raise QueryAccessDenied()
                await enforce_principal(
                    self._principal, ResourceType.SLUG, identity.slug, "slug:execute",
                    tenant=identity.store.schema, scope=scope, logger=self._logger,
                )
        if self._authorize_children is not None:
            # The definitions the children will execute: nothing is re-read after this check.
            await self._authorize_children(child_definitions, self._queries or {})

        if self._queries:
            for name, query in self._queries.items():
                conditions = self._conditions.pop(name, {})
                # Identity, dispatch and hook keys (FEAT-157) come only from the pipeline
                # entry; hooks are popped BEFORE the merge so they never reach QueryObject.
                _reject_reserved_conditions(name, conditions)
                query = dict(query)  # do not mutate self._queries (gate re-scans it)
                pre_hook, post_hook = pop_hooks(query)
                # those conditions be applied to the query
                query = {**conditions, **query}
                # FEAT-101: detect remote execution directive and resolve worker.
                # Pop remote/worker keys BEFORE passing to ThreadQuery so they
                # never reach QueryObject or any database driver.
                is_remote = query.pop("remote", False)
                worker_addr = query.pop("worker", None)
                # Also pop tenant key so it doesn't reach QueryObject or database driver
                query.pop("tenant", None)
                hooks = self._validate_source_hooks(
                    name, query, child_definitions.get(name), pre_hook, post_hook
                )
                remote_config = None
                if is_remote:
                    if worker_addr:
                        # Parse "host:port" string.
                        # rsplit handles IPv6 addresses or hostnames with colons.
                        parts = worker_addr.rsplit(":", 1)
                        host = parts[0]
                        if len(parts) > 1:
                            try:
                                port = int(parts[1])
                            except ValueError as err:
                                raise DriverError(
                                    f"Query {name!r}: invalid 'worker' address "
                                    f"{worker_addr!r} — port must be an integer."
                                ) from err
                        else:
                            port = QWORKER_PORT
                        remote_config = RemoteConfig(
                            host=host,
                            port=port,
                            timeout=QWORKER_TIMEOUT,
                        )
                    elif QWORKER_HOST:
                        host = QWORKER_HOST
                        port = QWORKER_PORT
                        remote_config = RemoteConfig(
                            host=host,
                            port=port,
                            timeout=QWORKER_TIMEOUT,
                            workers=QWORKER_WORKERS,
                        )
                    else:
                        raise DriverError(
                            f"Query {name!r} has remote=true but no worker address "
                            f"configured. Set 'worker' on the query or configure "
                            f"QWORKER_HOST/QWORKER_PORT."
                        )
                    self._remote_queries.append(name)
                # Row rules may read claims the principal does not carry.
                # self._principal stays as it is: it switches the keyed-only preflight and
                # error collapsing, which session callers do not get.
                child_principal = self._principal or principal_from_session(self._user_session)
                claims = self._child_claims(child_principal)
                try:
                    t = ThreadQuery(
                        name, query, self._request, self._queue,
                        remote_config=remote_config,
                        # .get(), not [name]: a raw inline query child (no
                        # 'slug' key) is deliberately skipped from
                        # resolved_stores above — it has no owned
                        # definition to resolve a store for — so it must
                        # dispatch with store=None (the existing, unowned
                        # legacy dispatch path) instead of raising KeyError.
                        store=resolved_stores.get(name),
                        definition=child_definitions.get(name),
                        hooks=hooks,
                        principal=child_principal,
                        **({"userinfo": claims} if claims else {}),
                        **(
                            {"credential_context": self._credential_context}
                            if self._credential_context
                            else {}
                        ),
                    )
                except Exception as ex:
                    raise self.Error(
                        message=f"Error Starting Query {name}: {ex}",
                        exception=ex
                    ) from ex
                tasks[name] = t
        if self._files:
            for name, file in self._files.items():
                if _declares_hooks(file):
                    raise DriverError(f"{name}: {_HOOKS_LOCATION_ERROR}")
                t = FileSource(
                    name, file, self._request, self._queue
                )
                tasks[name] = t
        if self._sources:
            from .sources import SOURCE_REGISTRY
            for entry in self._sources:
                for source_type, config in entry.items():
                    if _declares_hooks(config):
                        raise DriverError(f"{source_type}: {_HOOKS_LOCATION_ERROR}")
                    cls = SOURCE_REGISTRY.get(source_type)
                    if cls is None:
                        raise DriverError(
                            f"Unknown source type: {source_type!r}. "
                            f"Available: {list(SOURCE_REGISTRY.keys())}"
                        )
                    idx = sum(
                        1 for k in tasks
                        if k == source_type or k.startswith(f"{source_type}_")
                    )
                    name = source_type if idx == 0 else f"{source_type}_{idx}"
                    t = cls(name, config, self._request, self._queue)
                    await t.prepare(self._identity_context)
                    tasks[name] = t

        ## then, run all jobs:
        try:
            max_concurrent = max(1, conf.MULTIQS_MAX_CONCURRENT_THREADS)
            timeout = conf.MULTIQS_SOURCE_TIMEOUT_SECONDS
            pending = list(tasks.values())
            active = []

            while pending or active:
                while pending and len(active) < max_concurrent:
                    t = pending.pop(0)
                    if not t.is_alive():
                        t.start()
                    active.append(t)
                for t in list(active):
                    # Join off the event loop: a blocking t.join() here froze the HTTP loop for the
                    # whole thread run, serialising every concurrent request on the server.
                    await asyncio.to_thread(t.join, timeout)
                    if t.is_alive():
                        raise self.Error(
                            message=f"Source {t.slug!r} timed out after {timeout} seconds.",
                        )
                    active.remove(t)
                    if t.exc:
                        # Attach ownership to this child's failure event
                        # (TASK-731 AC-2) before raising — resolved from the
                        # preflighted store, never guessed from the output
                        # alias `t.slug`. The original exception/status
                        # handling below is preserved unchanged.
                        task_name = next(
                            (n for n, task in tasks.items() if task is t), None
                        )
                        child_store = resolved_stores.get(task_name)
                        if child_store is not None and isinstance(
                            t.exc, (DataNotFound, NoDataFound)
                        ):
                            self._logger.info(
                                "MultiQS child query returned no data (%s): %s",
                                ownership_fields(
                                    QueryIdentity(store=child_store, slug=t.slug)
                                ),
                                t.exc,
                            )
                        elif child_store is not None:
                            self._logger.warning(
                                "MultiQS child query failed (%s): %s",
                                ownership_fields(
                                    QueryIdentity(store=child_store, slug=t.slug)
                                ),
                                t.exc,
                            )
                        ## raise exception for this Query
                        if isinstance(t.exc, ParserError):
                            raise self.Error(
                                f"Error parsing Query Slug {t.slug}",
                                exception=t.exc
                            )
                        if isinstance(t.exc, SlugNotFound):
                            raise SlugNotFound(
                                f"Slug Not Found: {t.slug}"
                            )
                        if isinstance(t.exc, (DataNotFound, NoDataFound)):
                            raise DataNotFound(
                                f"No Data was Found on Query {t.slug}"
                            )
                        if isinstance(t.exc, TenantError):
                            # Checked BEFORE the broader (QueryException,
                            # DriverError) branch below — TenantError IS a
                            # QueryException subclass, and self.Error() both
                            # defaults code to 500 when not passed explicitly
                            # AND returns a plain QueryException, discarding
                            # the TenantError type identity the HTTP handler
                            # layer (handlers/multi.py) needs to match its
                            # own `except TenantError` branch. Re-raise a
                            # fresh TenantError with the SAME error_code so
                            # both the type and the stable machine code
                            # (query_not_found=404, tenant_store_unavailable=
                            # 503, ...) survive all the way to the response.
                            raise TenantError(
                                str(t.exc),
                                error_code=t.exc.error_code,
                            ) from t.exc
                        if isinstance(t.exc, UserFilterDenied):
                            # Same reason as TenantError above: keep the type
                            # so the handler answers 403.
                            raise UserFilterDenied(
                                reason_code=t.exc.reason_code,
                                slug=t.exc.slug,
                            ) from t.exc
                        if isinstance(t.exc, SemanticFieldDenied):
                            # Keep the type so the handler answers as the single route does.
                            raise SemanticFieldDenied(t.exc.field) from t.exc
                        if self._keyed_body_validator is not None and isinstance(t.exc, QueryAccessDenied):
                            # Keyed runs keep the type so the handler answers 404.
                            raise QueryAccessDenied() from t.exc
                        if isinstance(t.exc, (QueryException, DriverError)):
                            raise self.Error(
                                f"Query Error: {t.exc!s}",
                                exception=t.exc
                            )
                        else:
                            raise self.Error(
                                f"Error on Query: {t!s}",
                                exception=t.exc
                            )
            result = {}
        except (QueryException, DriverError):
            raise
        except Exception as ex:
            raise self.Error(
                message=f"Error on Query: {ex!s}",
                exception=ex
            ) from ex
        while not self._queue.empty():
            result |= await self._queue.get()
        ### Step 2: passing Results to virtual JOINs
        if 'Info' in self._options:
            obj = get_operator_module('Info')
            _info = self._options.pop('Info', {})
            try:
                info = obj(data=result, **_info)
                async with info as i:
                    result = await i.run()
                # JSON mode returns a str — nothing downstream can consume it
                if _info.get('output_format') == 'json':
                    return result, self._options
            except DataNotFound:
                raise
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error making Info: {ex!s}",
                    exception=ex
                ) from ex
        if 'Join' in self._options:
            obj = get_operator_module('Join')
            try:
                ## making Join of Data
                _join = self._options.pop('Join', {})
                if isinstance(_join, dict):
                    join = obj(data=result, **_join)
                    async with join as j:
                        result = await j.run()
                elif isinstance(_join, list):
                    for j in _join:
                        join = obj(data=result, **j)
                        async with join as jo:
                            result = await jo.run()
            except DataNotFound:
                raise
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error making JOIN: {ex!s}",
                    exception=ex
                ) from ex
        elif 'Concat' in self._options:
            obj = get_operator_module('Concat')
            _concat = self._options.pop('Concat', {})
            try:
                ## making Join of Data
                concat = obj(data=result, **_concat)
                async with concat as c:
                    result = await c.run()
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error on Concat: {ex!s}",
                    exception=ex
                ) from ex
        elif 'Melt' in self._options:
            try:
                obj = get_operator_module('Melt')
                _melt = self._options.pop('Melt', {})
                ## making Join of Data
                melt = obj(data=result, **_melt)
                async with melt as mt:
                    result = await mt.run()
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error on Melting Data: {ex!s}",
                    exception=ex
                ) from ex
        elif 'Merge' in self._options:
            obj = get_operator_module('Merge')
            _merge = self._options.pop('Merge', {})
            try:
                ## making Join of Data
                merge = obj(data=result, **_merge)
                async with merge as m:
                    result = await m.run()
            except (QueryException, Exception) as ex:
                raise self.Error(
                    message=f"Error on Merge: {ex!s}",
                    exception=ex
                ) from ex
        else:
            # Fallback is to passing one single Dataframe:
            if self._return_all is False:
                try:
                    if len(result.values()) == 1:
                        result = list(result.values())[0]
                except TypeError:
                    pass
        # Step 3: From Here: iterating over the options:
        _output = self._options.pop('Output', None)
        for step_name, step in self._options.items():
            if step_name == 'Transform':
                for s in step:  # iterating over the list of transformations
                    obj = None
                    for s_name, component in s.items():
                        if s_name == 'GoogleMaps':
                            try:
                                obj = GoogleMaps(data=result, **component)
                                async with obj as google:
                                    result = await google.run()
                            except DataNotFound as ex:
                                raise self.NotFound("No Data was Found after GoogleMaps.") from ex
                            except (QueryException, Exception) as ex:
                                raise self.Error(
                                    message=f"Error on GoogleMaps: {ex!s}",
                                    exception=ex
                                ) from ex
                        else:
                            try:
                                clobj = get_transform_module(s_name)
                                obj = clobj(data=result, **component)
                                async with obj as o:
                                    result = await o.run()
                            except ImportError:
                                raise
                            except DataNotFound as ex:
                                raise self.NotFound(f"No Data was Found after Transform {step_name}.") from ex
                            except Exception as ex:
                                raise self.Error(
                                    message=f"Error on Transform {step_name}, error: {ex}",
                                    exception=ex
                                ) from ex
                        continue
            if step_name == 'Filter':
                try:
                    ## making Join of Data
                    _filter = Filter(data=result, **step)
                    async with _filter as f:
                        result = await f.run()
                except DataNotFound as ex:
                    raise self.NotFound("No Data was Found after Filtering.") from ex
                except (QueryException, Exception) as ex:
                    raise self.Error(
                        message=f"Error on Filtering: {ex!s}",
                        exception=ex
                    ) from ex
            if step_name == 'GroupBy':
                try:
                    obj = get_operator_module('GroupBy')
                    ## Group By of Data:
                    groupby = obj(data=result, **step)
                    async with groupby as g:
                        result = await g.run()
                except DataNotFound as ex:
                    raise self.NotFound("No Data was Found after GroupBy.") from ex
                except (QueryException, Exception) as ex:
                    raise self.Error(
                        message=f"Error on GroupBy: {ex!s}",
                        exception=ex
                    ) from ex
            if step_name == 'Processors':
                continue
        ### Step 4: Check if result is empty or is a dictionary of dataframes:
        if result is None:
            raise self.Error(
                message="Empty Result",
                code=404
            )
        if self._return_all is False and (isinstance(result, dict) and len(result) == 1):
            # reduce to one single Dataframe:
            result = list(result.values())[0]
        ### Step 5: Optionally saving result to destination (registry-based dispatch)
        # Single authoritative Output executor (FEAT-146): fail-fast — the
        # first destination failure raises immediately and stops the loop
        # (no "continue to next destination" swallow).
        if _output:
            for step in _output:
                for step_name, component in step.items():
                    try:
                        from ...outputs.destinations import (
                            get_destination,  # deferred to avoid circular import
                        )
                        destination_cls = get_destination(step_name)
                        obj = destination_cls(data=result, **component)
                        result = await obj.run()
                    except OutputError as oe:
                        if getattr(oe, "step_name", None) is None:
                            oe.step_name = step_name
                        if getattr(oe, "category", None) is None:
                            oe.category = classify_output_error(oe)
                        self._logger.error(
                            "MultiQS: output destination '%s' failed: %s",
                            step_name,
                            oe,
                        )
                        raise
                    except DataNotFound:
                        # Preserve DataNotFound semantics unchanged.
                        raise
                    except Exception as dest_err:
                        self._logger.error(
                            "MultiQS: output destination '%s' failed: %s",
                            step_name,
                            dest_err,
                        )
                        raise OutputError(
                            str(dest_err),
                            step_name=step_name,
                            category=classify_output_error(dest_err),
                        ) from dest_err
        if result is None or len(result) == 0:
            raise DataNotFound(
                "QS Empty Result"
            )
        return result, self._options

    async def execute(self):
        """
        Execute the Query
        """
        return await self.query()
