"""Job Definitions for QSScheduler.

Three async callable job types for APScheduler:
- scheduled_query_job: Executes a single-source query by slug on a schedule
  (result discarded).
- scheduled_multiqs_job: Executes a multi-query by slug on a schedule via
  MultiQS (result tuple discarded).
- cache_refresh_job: Executes a single-source query to refresh its cache.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from navconfig.logging import logging

from querysource.ownership_logging import ownership_fields
from querysource.scheduler.history import tracked_run
from querysource.tenant_errors import TenantError
from querysource.tenants import contract_of

if TYPE_CHECKING:
    from querysource.scheduler.history import HistoryWriter, RunTicket
    from querysource.scheduler.notifications import NotificationManager
    from querysource.tenants import TenantOwnerEnvelope

logger = logging.getLogger("QSScheduler.Jobs")


# Scheduled runs executing right now in THIS worker, keyed by the physical owner
# identity (schema, table, slug). Pausing a job stops future dispatches, not one
# already running, so an explicit move consults this to refuse instead of moving
# the row out from under a live run (FEAT-176).
_IN_FLIGHT: dict[tuple, int] = {}


def _owner_key(owner: TenantOwnerEnvelope | None, slug: str) -> tuple:
    """Key a run by its physical owner; an envelope-less legacy job keys on the slug alone."""
    if owner is None:
        return (None, None, slug)
    return (owner.get("schema"), owner.get("table"), slug)


def kind_of(job_id: str) -> str:
    """Return ``query``, ``multi``, ``cache`` or ``unknown`` for a scheduler job id.

    Recognizes the legacy ``<kind>_<slug>`` shape of the default store and the
    ``qsj2-<kind>-<store digest>-<slug>`` shape of every other store.

    Args:
        job_id: APScheduler job id.
    """
    if job_id.startswith("qsj2-"):
        parts = job_id.split("-", 2)
        return parts[1] if len(parts) >= 2 and parts[1] in ("query", "multi", "cache") else "unknown"
    for kind in ("query", "multi", "cache"):
        if job_id.startswith(f"{kind}_"):
            return kind
    return "unknown"


def has_runs_in_flight() -> bool:
    """True while any scheduled or manual run is executing in this worker."""
    return bool(_IN_FLIGHT)


def in_flight(store: Any, slug: str) -> bool:
    """True when a scheduled run of ``slug`` in ``store`` is executing in this worker.

    An envelope-less legacy job runs against the default store, so its key is
    also consulted: refusing a move too often is safer than moving under a run.
    """
    return bool(
        _IN_FLIGHT.get((store.schema, store.table, slug), 0)
        or _IN_FLIGHT.get((None, None, slug), 0)
    )


@contextmanager
def _running(owner: TenantOwnerEnvelope | None, slug: str):
    """Count one in-flight scheduled execution for the duration of the block."""
    key = _owner_key(owner, slug)
    _IN_FLIGHT[key] = _IN_FLIGHT.get(key, 0) + 1
    try:
        yield
    finally:
        remaining = _IN_FLIGHT.get(key, 1) - 1
        if remaining > 0:
            _IN_FLIGHT[key] = remaining
        else:
            _IN_FLIGHT.pop(key, None)


def _raise_query_error(outcome: Any) -> None:
    """Raise the error ``QS.query()`` returns, instead of raising, in ``[result, error]``."""
    if isinstance(outcome, (list, tuple)) and len(outcome) == 2 and outcome[1]:
        error = outcome[1]
        raise error if isinstance(error, BaseException) else RuntimeError(str(error))


async def _revalidate_owner(query_obj: Any, owner: TenantOwnerEnvelope, slug: str) -> None:
    """Re-resolve the envelope's owner against the CURRENT registry before executing.

    The envelope was captured at scheduler startup / registration time; the
    registry/allowlist configuration can differ by the time the job actually
    runs (e.g. after a restart with a changed allowlist) — so the stale
    envelope alone is never trusted for execution (TASK-730 AC-1).

    Args:
        query_obj: A constructed QS/MultiQS instance (Connection subclass),
            used only to reach ``get_definition_repository()``.
        owner: The envelope captured when this job was (re)registered.
        slug: The query slug, for error messages only.

    Raises:
        TenantError: If the owner's tenant is no longer available, or the
            registry now resolves it to a materially different physical
            store than the one this job was scheduled against.
    """
    repo = await query_obj.get_definition_repository()
    current_store = repo.registry.resolve(owner.get("schema"))
    if (
        current_store.database_namespace != owner.get("database_namespace")
        or current_store.table != owner.get("table")
        or contract_of(current_store.has_program_slug) != owner.get("contract")
    ):
        raise TenantError(
            f"Scheduled job owner envelope for slug {slug!r} no longer "
            f"matches the current registry (schema={owner.get('schema')!r}); "
            "registry/allowlist configuration must have changed since this "
            "job was registered.",
            error_code="tenant_not_available",
        )


async def scheduled_query_job(
    slug: str,
    notification_manager: NotificationManager | None = None,
    *,
    owner: TenantOwnerEnvelope | None = None,
    job_id: str | None = None,
    guard: Callable[[str, str | None], Awaitable[RunTicket | bool]] | None = None,
    writer: HistoryWriter | None = None,
    **kwargs: Any
) -> None:
    """Revalidate owner and execute QS with matching runtime/cache context.

    Args:
        slug: The query slug to execute.
        notification_manager: Optional NotificationManager for error reporting.
        owner: Optional TenantOwnerEnvelope for tenant ownership validation.
            None preserves the pre-TASK-730 legacy/default behavior exactly.
        guard: Fire-time existence check bound by QSScheduler; a False
            result skips the run (the job was removed from this worker).
        job_id: The job's own real registered scheduler id, threaded in by
            QSScheduler at registration time. A non-default (tenant) store
            registers its job under the qualified ``qsj2-...`` id, not the
            legacy ``query_<slug>`` shape — falls back to that legacy guess
            only when the caller (e.g. an older registration path) never
            supplied it.
        **kwargs: Additional keyword arguments (ignored).
    """
    admission = await guard(slug, job_id) if guard is not None else True
    if not admission:
        return
    try:
        from querysource.queries.qs import QS
        tenant = owner.get("schema") if owner is not None else None
        with _running(owner, slug):
            async with tracked_run(admission, writer):
                qs = QS(slug=slug, tenant=tenant)
                if owner is not None:
                    await _revalidate_owner(qs, owner, slug)
                _raise_query_error(await qs.query())
    except Exception as exc:
        logger.warning(
            "Scheduled job failed for slug '%s' (%s): %s",
            slug, ownership_fields(owner), exc,
        )
        if notification_manager:
            notification_manager.notify(
                job_id=job_id or f"query_{slug}",
                slug=slug,
                error=exc
            )


async def scheduled_multiqs_job(
    slug: str,
    notification_manager: NotificationManager | None = None,
    *,
    owner: TenantOwnerEnvelope | None = None,
    job_id: str | None = None,
    guard: Callable[[str, str | None], Awaitable[RunTicket | bool]] | None = None,
    writer: HistoryWriter | None = None,
    run_as_user_id: int | None = None,
    identity_auth: Any = None,
    **kwargs: Any
) -> None:
    """Revalidate owner and preserve it through all pipeline children.

    Lazy-imports MultiQS and instantiates it with slug only (no request,
    no user_session, no conditions). Awaits ``MultiQS(slug=slug).query()``
    and discards the returned ``(result, options)`` tuple. The resolved
    ``tenant`` is threaded straight into MultiQS's own ``_tenant_selector``
    (TASK-727's parent-inheritance resolution then applies to every child
    query in the pipeline, exactly as it would for a request-driven call).

    On any exception, calls
    ``notification_manager.notify(job_id=<real registered id>, slug=slug,
    error=exc)`` exactly once, then returns without re-raising (mirroring
    ``scheduled_query_job`` APScheduler semantics).

    Reserved JSON sub-key: ``attributes.scheduler.output`` is
    forward-compatible and NOT interpreted in v1. It is parsed by the
    loader at startup (which logs a DEBUG line) but is not passed to
    this callable.

    Args:
        slug: The multi-query slug to execute.
        notification_manager: Optional NotificationManager for error reporting.
        owner: Optional TenantOwnerEnvelope for tenant ownership validation.
            None preserves the pre-TASK-730 legacy/default behavior exactly.
        guard: Fire-time existence check bound by QSScheduler; a False
            result skips the run (the job was removed from this worker).
        job_id: The job's own real registered scheduler id — see
            ``scheduled_query_job``'s docstring for why this must not be
            re-guessed as the legacy ``multi_<slug>`` shape.
        run_as_user_id: Stored user id for sessionless delegated sources.
        identity_auth: Auth handler used to resolve the delegated identity.
        **kwargs: Additional keyword arguments (ignored).
    """
    admission = await guard(slug, job_id) if guard is not None else True
    if not admission:
        return
    try:
        from querysource.queries import MultiQS
        tenant = owner.get("schema") if owner is not None else None
        with _running(owner, slug):
            async with tracked_run(admission, writer):
                if run_as_user_id is not None:
                    from querysource.auth.identity_tokens import SourceIdentityContext

                    qs = MultiQS(
                        slug=slug,
                        tenant=tenant,
                        identity_context=SourceIdentityContext.for_scheduler(run_as_user_id, identity_auth),
                    )
                else:
                    qs = MultiQS(slug=slug, tenant=tenant)
                if owner is not None:
                    await _revalidate_owner(qs, owner, slug)
                await qs.query()
    except Exception as exc:
        logger.warning(
            "Scheduled multi-query job failed for slug '%s' (%s): %s",
            slug, ownership_fields(owner), exc,
        )
        if notification_manager:
            notification_manager.notify(
                job_id=job_id or f"multi_{slug}",
                slug=slug,
                error=exc
            )


async def cache_refresh_job(
    slug: str,
    notification_manager: NotificationManager | None = None,
    *,
    owner: TenantOwnerEnvelope | None = None,
    job_id: str | None = None,
    guard: Callable[[str, str | None], Awaitable[RunTicket | bool]] | None = None,
    writer: HistoryWriter | None = None,
    **kwargs: Any
) -> None:
    """Refresh only this owner's current definition revision.

    Relies on the QS internal pipeline: when ``is_cached=True`` for the
    query slug, ``save_cache`` is called automatically by ``QS.query()``.
    Revalidating the owner before executing (see ``_revalidate_owner``)
    guarantees the refresh always targets the CURRENT definition revision
    for this exact owner, never a stale/reassigned one.

    Args:
        slug: The query slug whose cache should be refreshed.
        notification_manager: Optional NotificationManager for error reporting.
        owner: Optional TenantOwnerEnvelope for tenant ownership validation.
            None preserves the pre-TASK-730 legacy/default behavior exactly.
        guard: Fire-time existence check bound by QSScheduler; a False
            result skips the run (the job was removed from this worker).
        job_id: The job's own real registered scheduler id — see
            ``scheduled_query_job``'s docstring for why this must not be
            re-guessed as the legacy ``cache_<slug>`` shape.
        **kwargs: Additional keyword arguments (ignored).
    """
    admission = await guard(slug, job_id) if guard is not None else True
    if not admission:
        return
    try:
        from querysource.queries.qs import QS
        tenant = owner.get("schema") if owner is not None else None
        with _running(owner, slug):
            async with tracked_run(admission, writer):
                qs = QS(slug=slug, tenant=tenant)
                if owner is not None:
                    await _revalidate_owner(qs, owner, slug)
                _raise_query_error(await qs.query())
    except Exception as exc:
        logger.warning(
            "Cache refresh job failed for slug '%s' (%s): %s",
            slug, ownership_fields(owner), exc,
        )
        if notification_manager:
            notification_manager.notify(
                job_id=job_id or f"cache_{slug}",
                slug=slug,
                error=exc
            )
