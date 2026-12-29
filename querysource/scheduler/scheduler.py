"""QSScheduler Core — Embedded APScheduler for QuerySource.

Creates scheduled jobs from public.queries definitions.
Gated behind ENABLE_QS_SCHEDULER config flag.

Job routing:
    - provider='multi'  -> scheduled_multiqs_job (id: multi_<slug>)
    - otherwise         -> scheduled_query_job   (id: query_<slug>)

Cache-refresh jobs (id: cache_<slug>) are registered ONLY for
non-multi rows where is_cached=True.

Reserved JSON sub-key:
    attributes.scheduler.output -- parsed but ignored in v1; reserved
    for a future result-handling patch (see FEAT-092).
"""
import asyncio
import hashlib
import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Any, Optional, Union
from urllib.parse import quote
from uuid import uuid4

from aiohttp import web
from apscheduler.events import EVENT_JOB_MAX_INSTANCES, EVENT_JOB_MISSED, JobExecutionEvent
from apscheduler.executors.asyncio import AsyncIOExecutor
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from navconfig.logging import logging

from querysource.conf import (
    QS_SCHEDULER_COALESCE,
    QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT,
    QS_SCHEDULER_HISTORY_READ_TIMEOUT,
    QS_SCHEDULER_INTERVAL_ANCHOR,
    QS_SCHEDULER_MAX_INSTANCES,
    QS_SCHEDULER_SLOT_LOOKBACK,
    QS_SCHEDULER_TIMEZONE,
)
from querysource.repositories import DefinitionRepository
from querysource.repositories.definitions import RUN_AS_COLUMN
from querysource.scheduler.history import (
    HistoryUnavailable,
    HistoryWriter,
    RunHistory,
    RunTicket,
    occurrence_id,
    scheduled_slot,
)
from querysource.scheduler.jobs import (
    cache_refresh_job,
    has_runs_in_flight,
    scheduled_multiqs_job,
    scheduled_query_job,
)
from querysource.scheduler.jobs import (
    kind_of as _kind_of,
)
from querysource.scheduler.notifications import AlertCallback, NotificationManager
from querysource.tenant_errors import TenantError
from querysource.tenants import (
    QueryIdentity,
    QueryStore,
    TenantOwnerEnvelope,
    TenantRegistry,
    owner_envelope,
)

logger = logging.getLogger("QSScheduler")

# Mapping from day-of-week string to Python weekday int (mon=0 .. sun=6).
# Used by _biweekly_anchor to roll an anchor date to the target weekday.
_DOW_TO_INT = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}


def _biweekly_anchor(
    start_date: Union[str, datetime],
    day_of_week: Union[str, int],
    hour: int,
    minute: int,
) -> datetime:
    """Return a datetime anchored on the requested day-of-week at hour:minute.

    Rolls forward from start_date until the target weekday is reached, then
    applies the requested hour and minute.

    Note:
        ``start_date`` is the recommended way to pin the biweekly cadence
        phase.  Without it the ``week='*/2'`` CronTrigger path is used, which
        is subject to ISO-week phase ambiguity when the scheduler is deployed
        at different times of the year.

    Args:
        start_date: A ``"YYYY-MM-DD"`` / ISO-8601 string or a datetime object.
        day_of_week: APScheduler day-of-week string (``"mon"``..``"sun"``)
            or integer 0-6 (mon=0).
        hour: Hour component for the anchor time (0-23).
        minute: Minute component for the anchor time (0-59).

    Returns:
        A naive datetime at the first occurrence of day_of_week on or after
        start_date, at hour:minute:00.

    Raises:
        TypeError: If start_date is neither a str nor a datetime.
        ValueError: If day_of_week is an integer outside [0, 6].
        KeyError: If day_of_week is an unrecognised string (caught by the
            caller's outer except block in _parse_trigger).
    """
    if isinstance(start_date, str):
        anchor = datetime.fromisoformat(start_date)
    elif isinstance(start_date, datetime):
        anchor = start_date
    else:
        raise TypeError(
            f"biweekly start_date must be str or datetime, got {type(start_date).__name__}"
        )
    anchor = anchor.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if isinstance(day_of_week, str):
        target_dow = _DOW_TO_INT[day_of_week.lower()]  # KeyError propagates
    else:
        target_dow = int(day_of_week)
        if not (0 <= target_dow <= 6):
            raise ValueError(
                f"biweekly day_of_week int must be 0-6 (mon=0..sun=6), got {target_dow}"
            )
    while anchor.weekday() != target_dow:
        anchor = anchor + timedelta(days=1)
    return anchor


class RunInProgress(Exception):
    """A manual run of the job is still running."""

    def __init__(self, run_id: str) -> None:
        """Keep the id of the run already in progress."""
        super().__init__(run_id)
        self.run_id = run_id


# Seconds between attempts to finish the history setup after a failed startup.
_HISTORY_RETRY_INITIAL = 30.0
_HISTORY_RETRY_MAX = 600.0


class QSScheduler:
    """Embedded APScheduler for QuerySource.

    Creates scheduled jobs from public.queries definitions.
    Gated behind ENABLE_QS_SCHEDULER config flag.
    """

    # Run history stays off until startup wires it (FEAT-181).
    _history: RunHistory | None = None
    _writer: HistoryWriter | None = None
    _alerts: AlertCallback | None = None
    _history_retry: asyncio.Task | None = None
    _registered_jobs: dict | None = None

    def __init__(self, loop: asyncio.AbstractEventLoop = None):
        self.logger = logger
        self._loop = loop
        self._timezone = QS_SCHEDULER_TIMEZONE
        self._scheduler: AsyncIOScheduler = None
        self._notification_manager = NotificationManager()
        # Overwritten in startup() with the app's published qs_tenant_registry
        # (set by QuerySource.qs_start(), which the app's on_startup order
        # guarantees runs before scheduler startup — see querysource/
        # services.py QuerySource.qs_start()). The placeholder TenantRegistry()
        # here is intentionally never discovered — its .stores() is always
        # empty — it exists only so resolve()/_is_default_store() have a
        # working legacy fallback for any call before startup() runs.
        self._registry: TenantRegistry = TenantRegistry()
        # Populated in startup() from the app's published qs_definition_repository.
        # Never construct one locally: it needs the real, loop-bound
        # connection_factory from QuerySource's own connection (TASK-720),
        # not a scheduler-owned one.
        self._repository: DefinitionRepository | None = None
        self._job_notify: dict[str, str] = {}
        self._manual_tasks: set[asyncio.Task] = set()
        # Serializes check-and-claim so simultaneous requests cannot both start a run.
        self._manual_lock = asyncio.Lock()

    def _create_scheduler(self) -> AsyncIOScheduler:
        """Create an AsyncIOScheduler with MemoryJobStore and AsyncIOExecutor."""
        return AsyncIOScheduler(
            jobstores={"default": MemoryJobStore()},
            executors={"default": AsyncIOExecutor()},
            job_defaults={
                "coalesce": QS_SCHEDULER_COALESCE,
                "max_instances": QS_SCHEDULER_MAX_INSTANCES,
            },
            timezone=self._timezone,
        )

    def _owner_envelope(self, store: QueryStore) -> TenantOwnerEnvelope:
        """Build the validated owner envelope carried in every scheduled job's kwargs."""
        return owner_envelope(store)

    def _is_default_store(self, store: QueryStore) -> bool:
        """True when ``store`` is the registry's configured/legacy default.

        Uses the registry's own public ``resolve()`` fallback (never reaches
        into a private attribute) so this stays correct whether or not a
        configured default was discovered.
        """
        if self._registry is None:
            return True
        return store == self._registry.resolve()

    def _qualified_job_id(self, base_id: str, slug: str, store: QueryStore) -> str:
        """Retain the legacy id for the configured default store; qualify every other store.

        ``qsj2-<kind>-<store_digest>-<url-safe-slug>`` keeps an identical
        slug living in two different physical stores from colliding in the
        scheduler's single flat job-id namespace (AC-2).

        Args:
            base_id: The legacy id (e.g. ``"query_<slug>"``).
            slug: The query slug.
            store: The resolved QueryStore owning this row.

        Returns:
            ``base_id`` unchanged for the default store, else a qualified
            ``qsj2-...`` id.
        """
        if self._is_default_store(store):
            return base_id
        kind = base_id.split("_", 1)[0]
        store_key = f"{store.database_namespace}:{store.schema}:{store.table}"
        store_digest = hashlib.sha256(store_key.encode()).hexdigest()[:12]
        return f"qsj2-{kind}-{store_digest}-{quote(slug, safe='')}"

    def _parse_trigger(
        self, schedule_type: str, schedule: dict
    ) -> Optional[BaseTrigger]:
        """Parse a schedule definition into an APScheduler trigger.

        Args:
            schedule_type: One of 'cron', 'crontab', 'interval',
                'hourly', 'daily', 'weekly', 'monthly', 'biweekly'.
            schedule: Trigger-specific kwargs (shape per spec §2 Data Models).

        Returns:
            An APScheduler trigger instance, or None if parsing fails.
        """
        try:
            tz = schedule.get("timezone", self._timezone)
            if schedule_type == "interval":
                if "start_date" not in schedule:
                    # FEAT-181: deterministic anchor so every worker computes the same slots.
                    # Without "timezone" the anchor would be read in each host's local zone.
                    schedule = {**schedule, "start_date": QS_SCHEDULER_INTERVAL_ANCHOR, "timezone": tz}
                return IntervalTrigger(**schedule)
            elif schedule_type == "crontab":
                crontab_expr = schedule["crontab"]
                return CronTrigger.from_crontab(crontab_expr, timezone=tz)
            elif schedule_type == "cron":
                return CronTrigger(**schedule)
            elif schedule_type == "hourly":
                return CronTrigger(
                    minute=schedule["minute"],
                    timezone=tz,
                )
            elif schedule_type == "daily":
                return CronTrigger(
                    hour=schedule["hour"],
                    minute=schedule["minute"],
                    timezone=tz,
                )
            elif schedule_type == "weekly":
                return CronTrigger(
                    day_of_week=schedule["day_of_week"],
                    hour=schedule["hour"],
                    minute=schedule["minute"],
                    timezone=tz,
                )
            elif schedule_type == "monthly":
                return CronTrigger(
                    day=schedule["day"],
                    hour=schedule["hour"],
                    minute=schedule["minute"],
                    timezone=tz,
                )
            elif schedule_type == "biweekly":
                day_of_week = schedule["day_of_week"]
                hour = schedule["hour"]
                minute = schedule["minute"]
                start_date = schedule.get("start_date")
                if start_date is not None:
                    anchor = _biweekly_anchor(start_date, day_of_week, hour, minute)
                    return IntervalTrigger(
                        weeks=2,
                        start_date=anchor,
                        timezone=tz,
                    )
                return CronTrigger(
                    week="*/2",
                    day_of_week=day_of_week,
                    hour=hour,
                    minute=minute,
                    timezone=tz,
                )
            else:
                self.logger.error(
                    "Unknown schedule_type '%s' — skipping", schedule_type
                )
                return None
        except Exception as exc:
            self.logger.error(
                "Failed to parse trigger (type=%s): %s", schedule_type, exc
            )
            return None

    def _register_query_row(
        self, row: dict, store: QueryStore | None = None
    ) -> Optional[str]:
        """Register the scheduled-query (or multi-query) job for a single row.

        Shared by the startup bulk-load and the runtime :meth:`register_slug`
        path so both behave identically.

        Args:
            row: A query row from the resolved store's queries table.
            store: The resolved QueryStore owning this row; None resolves
                to the registry's configured/legacy default (TASK-729).

        Returns:
            The registered job id, or None when the row has no valid
            ``attributes.scheduler`` definition.
        """
        if store is None:
            store = self._registry.resolve()
        slug = row["query_slug"]
        attributes = row.get("attributes") or {}
        if isinstance(attributes, str):
            try:
                attributes = json.loads(attributes)
            except json.JSONDecodeError:
                attributes = {}
        scheduler_def = attributes.get("scheduler")
        if not scheduler_def:
            return None
        schedule_type = scheduler_def.get("schedule_type")
        schedule = scheduler_def.get("schedule")
        if not schedule_type or not schedule:
            self.logger.warning(
                f"Query '{slug}' has incomplete scheduler definition — skipping"
            )
            return None
        trigger = self._parse_trigger(schedule_type, schedule)
        if trigger is None:
            return None

        owner_envelope = self._owner_envelope(store)
        provider = row.get("provider")
        if provider == "multi":
            # Reserved output sub-key — parse, log at DEBUG, do NOT pass into kwargs.
            reserved_output = scheduler_def.get("output")
            if reserved_output:
                self.logger.debug(
                    "Query '%s' declares reserved attributes.scheduler.output — "
                    "ignored in v1 (forward-compatible).",
                    slug,
                )

            # Misconfig WARN (Q1 resolution from spec §8).
            raw = row.get("query_raw") or ""
            try:
                payload = json.loads(raw) if isinstance(raw, str) and raw.strip() else None
            except json.JSONDecodeError:
                payload = None
            if not (isinstance(payload, dict)
                    and ("queries" in payload or "files" in payload
                         or "sources" in payload)):
                self.logger.warning(
                    "Multi-query slug '%s' has query_raw that is not a multi-query "
                    "JSON payload — MultiQS will fall back to single-query mode "
                    "at runtime.",
                    slug,
                )

            job_id = self._qualified_job_id(f"multi_{slug}", slug, store)
            self._scheduler.add_job(
                scheduled_multiqs_job,
                trigger=trigger,
                id=job_id,
                name=f"Scheduled multi-query: {slug}",
                replace_existing=True,
                kwargs={
                    "slug": slug,
                    "notification_manager": self._notification_manager,
                    "owner": owner_envelope,
                    # The job's own real registered id — a non-default
                    # store's job is registered under the qualified
                    # "qsj2-..." id, not the legacy "multi_<slug>" shape a
                    # notify() callback would otherwise have to guess.
                    "job_id": job_id,
                    "guard": partial(self.admit, store),
                    "writer": self._writer,
                    "run_as_user_id": row.get(RUN_AS_COLUMN),
                    "identity_auth": getattr(self, "_auth", None),
                },
            )
            self._apply_scheduler_options(row, job_id, attributes=attributes)
            self.logger.info("Registered scheduled multi-query job: %s", job_id)
            return job_id

        # Single-query path.
        job_id = self._qualified_job_id(f"query_{slug}", slug, store)
        self._scheduler.add_job(
            scheduled_query_job,
            trigger=trigger,
            id=job_id,
            name=f"Scheduled query: {slug}",
            replace_existing=True,
            kwargs={
                "slug": slug,
                "notification_manager": self._notification_manager,
                "owner": owner_envelope,
                # See the multi-query registration above — the job's own
                # real registered id, not a guessed legacy shape.
                "job_id": job_id,
                "guard": partial(self.admit, store),
                "writer": self._writer,
            },
        )
        self._apply_scheduler_options(row, job_id, attributes=attributes)
        self.logger.info(f"Registered scheduled query job: {job_id}")
        return job_id

    def _apply_scheduler_options(self, row: dict, job_id: str, *, attributes: dict | None = None) -> None:
        """Record per-job options after registering a job."""
        # APScheduler drops a job before running its last occurrence; admit() still needs its trigger.
        if self._registered_jobs is None:
            self._registered_jobs = {}
        self._registered_jobs[job_id] = self._scheduler.get_job(job_id)
        if attributes is None:
            attributes = row.get("attributes") or {}
            if isinstance(attributes, str):
                try:
                    attributes = json.loads(attributes)
                except json.JSONDecodeError:
                    attributes = {}
        scheduler_def = attributes.get("scheduler") or {}
        notify = scheduler_def.get("notify")
        if notify:
            if not hasattr(self, "_job_notify"):
                self._job_notify = {}
            self._job_notify[job_id] = notify
        else:
            # A re-registration without an override must drop the previous one.
            getattr(self, "_job_notify", {}).pop(job_id, None)

    def _load_scheduled_queries(self, rows: list) -> int:
        """Register ScheduledQueryJob for rows with attributes.scheduler.

        Routes by provider:
            - provider='multi' -> scheduled_multiqs_job (id: multi_<slug>)
            - otherwise        -> scheduled_query_job   (id: query_<slug>)

        Args:
            rows: Query rows from public.queries.

        Returns:
            Number of jobs registered.
        """
        return sum(1 for row in rows if self._register_query_row(row) is not None)

    def _register_cache_row(
        self, row: dict, store: QueryStore | None = None
    ) -> Optional[str]:
        """Register the cache-refresh job for a single row.

        Multi-slugs (provider='multi') are skipped unconditionally: their
        sub-slug caches are written by normal QS execution.

        Args:
            row: A query row from the resolved store's queries table.
            store: The resolved QueryStore owning this row; None resolves
                to the registry's configured/legacy default (TASK-729).

        Returns:
            The registered job id, or None when the row is not cache-schedulable.
        """
        if row.get("provider") == "multi":
            return None
        slug = row["query_slug"]
        if not row.get("is_cached", False):
            return None
        cache_options = row.get("cache_options") or {}
        schedule_type = cache_options.get("schedule_type")
        schedule = cache_options.get("schedule")
        if not schedule_type or not schedule:
            return None
        trigger = self._parse_trigger(schedule_type, schedule)
        if trigger is None:
            return None
        if store is None:
            store = self._registry.resolve()
        owner_envelope = self._owner_envelope(store)
        job_id = self._qualified_job_id(f"cache_{slug}", slug, store)
        self._scheduler.add_job(
            cache_refresh_job,
            trigger=trigger,
            id=job_id,
            name=f"Cache refresh: {slug}",
            replace_existing=True,
            kwargs={
                "slug": slug,
                "notification_manager": self._notification_manager,
                "owner": owner_envelope,
                # See the multi-query registration above — the job's own
                # real registered id, not a guessed legacy shape.
                "job_id": job_id,
                "guard": partial(self.admit, store),
                "writer": self._writer,
            },
        )
        self._apply_scheduler_options(row, job_id)
        self.logger.info(f"Registered cache refresh job: {job_id}")
        return job_id

    def _load_cache_refresh_jobs(self, rows: list) -> int:
        """Register CacheRefreshJob for rows with cache_options schedule and is_cached=True.

        Args:
            rows: Query rows from public.queries.

        Returns:
            Number of jobs registered.
        """
        return sum(1 for row in rows if self._register_cache_row(row) is not None)

    # ─── Runtime job management (no restart) ────────────────────────────────
    # APScheduler supports add/remove/pause/resume on a running scheduler, so a
    # slug's schedule can be (un)registered live. The DB remains the source of
    # truth: on the next restart, startup rebuilds every job from public.queries.

    def _slug_job_ids(self, slug: str, *, store: QueryStore | None = None) -> list:
        """All possible APScheduler job ids derived from a slug, owned by ``store`` alone.

        Retains the legacy ids for the configured default store; for any
        other store, returns ONLY the qualified ``qsj2-...`` ids — never
        the legacy ids too. Mixing in the legacy ids for a non-default
        store would make :meth:`register_slug` remove the DEFAULT store's
        identically-named job as a side effect of syncing an unrelated
        tenant's slug (AC-3 "mutation of one owner must not remove another
        owner job").

        Args:
            slug: The query slug.
            store: The resolved QueryStore; None resolves to the registry's
                configured/legacy default.

        Returns:
            The job ids that belong to this slug in this store only.
        """
        if store is None:
            store = self._registry.resolve()
        legacy_ids = [f"query_{slug}", f"multi_{slug}", f"cache_{slug}"]
        if self._is_default_store(store):
            return legacy_ids
        return [self._qualified_job_id(base_id, slug, store) for base_id in legacy_ids]

    async def _fetch_slug_row(
        self, slug: str, *, tenant: str | None = None
    ) -> dict | None:
        """Use the definition repository; distinguish missing row from unavailable store.

        Args:
            slug: The query slug.
            tenant: The tenant selector; None resolves to the registry's
                configured/legacy default store.

        Returns:
            A row dict shaped like the startup loader expects, or None when
            the slug doesn't exist in the resolved store. A store/connection
            failure is logged and also returns None (AC-4 distinguishes the
            two in the log message — a missing definition is DEBUG, a store
            failure is WARNING — but both are equally "nothing to
            (re)register" for the caller).
        """
        if self._repository is None:
            self.logger.error(
                "QSScheduler: definition repository unavailable; cannot fetch "
                "slug '%s' — has the scheduler been started?", slug
            )
            return None
        try:
            store = self._registry.resolve(tenant)
        except TenantError as exc:
            self.logger.warning(
                "QSScheduler: tenant '%s' not available: %s", tenant, exc
            )
            return None

        try:
            identity = QueryIdentity(store=store, slug=slug)
            loaded = await self._repository.get(identity)
        except TenantError as exc:
            if exc.error_code == "query_not_found":
                self.logger.debug(
                    "QSScheduler: slug '%s' not found in %s.%s",
                    slug, store.schema, store.table,
                )
            else:
                self.logger.warning(
                    "QSScheduler: store %s.%s unavailable for slug '%s': %s",
                    store.schema, store.table, slug, exc,
                )
            return None
        except Exception as exc:
            # A raw driver/connection failure — never TenantError-wrapped by
            # the repository — must not be mistaken for a missing definition.
            self.logger.warning(
                "QSScheduler: store %s.%s unavailable for slug '%s': %s",
                store.schema, store.table, slug, exc,
            )
            return None

        runtime = loaded.runtime
        return {
            "query_slug": getattr(runtime, "query_slug", slug),
            "attributes": getattr(runtime, "attributes", None),
            "cache_options": getattr(runtime, "cache_options", None),
            "provider": getattr(runtime, "provider", None),
            "is_cached": getattr(runtime, "is_cached", False),
            "query_raw": getattr(runtime, "query_raw", None),
            RUN_AS_COLUMN: await self._run_as_for(identity),
        }

    async def _run_as_for(self, identity: Any) -> int | None:
        """Return the stored run-as user when repository support is available.

        Args:
            identity: Query identity used to resolve the stored user.

        Returns:
            The stored user id, or None if it cannot be read.
        """
        getter = getattr(self._repository, "get_run_as", None)
        if getter is None:
            return None
        try:
            return await getter(identity)
        except Exception as exc:  # noqa: BLE001 - an optional column must not block sync.
            self.logger.warning("QSScheduler: could not resolve run-as user: %s", exc)
            return None

    def remove_job(self, job_id: str) -> bool:
        """Remove a single job from the live scheduler.

        Returns:
            True if a job was removed, False if it didn't exist.
        """
        if self._scheduler is None or self._scheduler.get_job(job_id) is None:
            return False
        self._scheduler.remove_job(job_id)
        self.logger.info("Removed scheduler job: %s", job_id)
        return True

    def set_job_paused(self, job_id: str, paused: bool) -> bool:
        """Pause or resume a live job.

        Returns:
            True on success, False if the job doesn't exist.
        """
        if self._scheduler is None or self._scheduler.get_job(job_id) is None:
            return False
        if paused:
            self._scheduler.pause_job(job_id)
            self.logger.info("Paused scheduler job: %s", job_id)
        else:
            self._scheduler.resume_job(job_id)
            self.logger.info("Resumed scheduler job: %s", job_id)
        return True

    def _on_job_skipped(self, event: JobExecutionEvent) -> None:
        """Enqueue a history event for a missed or max-instances job."""
        if self._writer is None:
            return
        job = self._scheduler.get_job(event.job_id) if self._scheduler is not None else None
        if job is None:
            return
        kwargs = job.kwargs or {}
        if event.code == EVENT_JOB_MISSED:
            status, run_times = "missed", [event.scheduled_run_time]
        else:
            # MAX_INSTANCES is a JobSubmissionEvent: it carries a list of run times.
            status, run_times = "skipped", event.scheduled_run_times
        for run_time in run_times:
            self._writer.skipped(
                occurrence_id=occurrence_id(event.job_id, run_time),
                job_id=event.job_id,
                slug=kwargs.get("slug", event.job_id),
                kind=_kind_of(event.job_id),
                owner=kwargs.get("owner"),
                scheduled_for=run_time,
                status=status,
            )

    async def set_job_paused_durable(
        self,
        job_id: str,
        paused: bool,
        *,
        user: str | None,
        reason: str | None = None,
    ) -> bool:
        """Persist a slug's pause state; every worker honors it at its next fire.

        Args:
            job_id: Scheduler job id; the pause applies to every job of its slug.
            paused: True to pause, False to resume.
            user: User who asked.
            reason: Optional free-text reason.

        Returns:
            False when the job is unknown here or the slug no longer exists.
        """
        job = self._scheduler.get_job(job_id) if self._scheduler is not None else None
        if job is None or self._repository is None:
            return False
        kwargs = job.kwargs or {}
        slug = kwargs.get("slug")
        if not slug:
            return False
        store = self._job_store(job)
        ok = await self._repository.set_schedule_paused(store, slug, paused=paused, user=user, reason=reason)
        if not ok:
            return False
        if not paused:
            # Also lift a local, in-memory pause (FEAT-176's move) on the addressed job.
            self.set_job_paused(job_id, False)
        return True

    def _job_store(self, job: Any) -> QueryStore:
        """Resolve the store owning a job's definition."""
        owner = (job.kwargs or {}).get("owner") or {}
        return self._registry.resolve(owner["schema"]) if owner else self._registry.resolve()

    async def paused_job_ids(self, jobs: list) -> set[str]:
        """Return the ids of ``jobs`` whose stored definition is paused.

        One bounded read per store. A store that cannot be read is logged and
        reports none of its jobs as paused; this never raises.

        Args:
            jobs: APScheduler jobs.
        """
        if self._repository is None:
            return set()
        by_store: dict[QueryStore, list[tuple[str, str]]] = {}
        for job in jobs:
            slug = (job.kwargs or {}).get("slug")
            if not slug:
                continue
            try:
                by_store.setdefault(self._job_store(job), []).append((job.id, slug))
            except TenantError as exc:
                self.logger.warning("QSScheduler: cannot resolve the store of job %s: %s", job.id, exc)
        paused_ids: set[str] = set()
        for store, entries in by_store.items():
            try:
                slugs = await asyncio.wait_for(
                    self._repository.paused_slugs(store), QS_SCHEDULER_HISTORY_READ_TIMEOUT
                )
            except Exception as exc:  # noqa: BLE001 - listing jobs must not fail
                self.logger.warning("QSScheduler: cannot read paused slugs of %s.%s: %s", store.schema, store.table, exc)
                continue
            paused_ids.update(job_id for job_id, slug in entries if slug in slugs)
        return paused_ids

    async def run_now(self, job_id: str, *, user: str | None) -> RunTicket:
        """Start an on-demand run of a registered job.

        Args:
            job_id: Scheduler job id.
            user: User who asked for the run.

        Returns:
            The ticket of the claimed ``manual`` run; the job runs in the background.

        Raises:
            KeyError: unknown job in this worker.
            RunInProgress: a manual run of job_id is still running.
            RuntimeError: history unavailable (cannot record a manual run).
        """
        job = self._scheduler.get_job(job_id) if self._scheduler is not None else None
        if job is None:
            raise KeyError(job_id)
        if self._history is None:
            raise RuntimeError("history unavailable")
        kwargs = dict(job.kwargs or {})
        async with self._manual_lock:
            running = await self._history.manual_running(job_id)
            if running:
                raise RunInProgress(running)
            try:
                ticket = await self._history.claim(
                    occurrence_id=uuid4().hex,
                    job_id=job_id,
                    slug=kwargs.get("slug"),
                    kind=_kind_of(job_id),
                    owner=kwargs.get("owner"),
                    scheduled_for=datetime.now(timezone.utc),
                    trigger="manual",
                    requested_by=user,
                )
            except Exception as exc:
                raise HistoryUnavailable(f"history unavailable: {exc!r}") from exc
        if ticket is None:
            raise RuntimeError(f"manual run of {job_id} could not be claimed")

        async def _preclaimed(_slug: str, _job_id: str | None) -> RunTicket:
            return ticket

        kwargs["guard"] = _preclaimed
        kwargs["writer"] = self._writer
        task = asyncio.get_running_loop().create_task(job.func(**kwargs))
        self._manual_tasks.add(task)
        task.add_done_callback(self._manual_tasks.discard)
        return ticket

    async def _cancel_manual_runs(self) -> None:
        """Cancel pending manual runs and wait, bounded, for them to finish."""
        if not getattr(self, "_manual_tasks", None):
            return
        # A task cancelled before its first step never records its failure.
        await asyncio.sleep(0)
        tasks = set(self._manual_tasks)
        if not tasks:
            return
        for task in tasks:
            task.cancel("worker shutdown")
        _, pending = await asyncio.wait(tasks, timeout=QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT)
        if pending:
            self.logger.warning("QSScheduler: %d manual run(s) did not stop in time", len(pending))

    async def _wait_for_cancelled_runs(self) -> None:
        """Wait, bounded, until cancelled scheduled runs have enqueued their outcome."""
        deadline = asyncio.get_running_loop().time() + QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT
        # AsyncIOScheduler defers its shutdown to the next loop iteration.
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        while has_runs_in_flight() and asyncio.get_running_loop().time() < deadline:  # noqa: ASYNC110 - no event
            await asyncio.sleep(0.05)

    def pause_slug_jobs(self, slug: str, store: QueryStore) -> list:
        """Pause this worker's running jobs for ``slug`` in ``store``; return the paused ids.

        Already-paused jobs are left alone so a rollback never resumes them.
        """
        if self._scheduler is None:
            return []
        paused = []
        for jid in self._slug_job_ids(slug, store=store):
            job = self._scheduler.get_job(jid)
            if job is not None and job.next_run_time is not None and self.set_job_paused(jid, True):
                paused.append(jid)
        return paused

    def remove_slug_jobs(self, slug: str, store: QueryStore) -> list:
        """Remove this worker's jobs for ``slug`` in ``store``; return the removed ids."""
        return [jid for jid in self._slug_job_ids(slug, store=store) if self.remove_job(jid)]

    async def definition_present(self, store: QueryStore, slug: str, job_id: str | None) -> bool:
        """Fire-time guard: True when the slug still exists in the job's store.

        Each worker owns an in-memory scheduler, so a move/delete served by another
        worker leaves a stale job here: it is skipped and removed from this worker.
        A failed check never blocks the job (its own error handling applies).
        """
        if self._repository is None:
            return True
        try:
            present = await self._repository.exists(store, slug)
        except Exception as exc:  # noqa: BLE001 - the guard must not block a job
            self.logger.warning(
                "QSScheduler: existence check failed for '%s' in %s.%s: %s",
                slug, store.schema, store.table, exc,
            )
            return True
        if present:
            return True
        self.logger.info(
            "QSScheduler: '%s' no longer exists in %s.%s; skipping and removing job %s",
            slug, store.schema, store.table, job_id,
        )
        if job_id:
            self.remove_job(job_id)
        return False

    async def admit(self, store: QueryStore, slug: str, job_id: str | None) -> RunTicket | bool:
        """Admit an existing, unpaused occurrence, claiming it when history is enabled."""
        # Read before the round trip below, so workers do not straddle a slot boundary.
        now = datetime.now(timezone.utc)
        if self._repository is not None:
            try:
                present, paused = await self._repository.schedule_state(store, slug)
            except Exception as exc:
                self.logger.warning("QSScheduler: schedule_state failed for '%s': %s", slug, exc)
                present, paused = True, False
            if not present:
                self.logger.info(
                    "QSScheduler: '%s' no longer exists in %s.%s; skipping and removing job %s",
                    slug,
                    store.schema,
                    store.table,
                    job_id,
                )
                if job_id:
                    self.remove_job(job_id)
                return False
            if paused:
                # Skip without pausing the local job: it must keep firing to notice a resume.
                return False
        if self._history is None or job_id is None:
            return True
        job = self._scheduler.get_job(job_id) if self._scheduler is not None else None
        if job is None:
            job = (self._registered_jobs or {}).get(job_id)
        if job is None:
            return True
        try:
            slot = scheduled_slot(job.trigger, now, lookback=timedelta(seconds=QS_SCHEDULER_SLOT_LOOKBACK))
            ticket = await self._history.claim(
                occurrence_id=occurrence_id(job_id, slot),
                job_id=job_id,
                slug=slug,
                kind=_kind_of(job_id),
                owner=(job.kwargs or {}).get("owner"),
                scheduled_for=slot,
            )
        except Exception as exc:
            self.logger.error("QSScheduler: claim failed for %s, running untracked: %s", job_id, exc)
            if self._alerts is not None:
                self._alerts.warn_history_unavailable(job_id, slug)
            return True
        return ticket if ticket is not None else False

    async def register_slug(self, slug: str, *, tenant: str | None = None) -> dict:
        """Synchronize only the selected owner's scheduled jobs (no restart).

        Reads the current row from the resolved store, removes any existing
        jobs for the slug **in that same store only** (AC-3 — mutating one
        owner's slug must never remove another owner's job for the same
        slug text), then (re)registers query/multi/cache jobs from its
        current ``attributes.scheduler`` / ``cache_options``. Removing the
        scheduler definition and calling this effectively unregisters the
        slug's job for that owner.

        Args:
            slug: The query slug to (re)sync.
            tenant: The tenant selector; None resolves to the registry's
                configured/legacy default store.

        Returns:
            ``{"slug": ..., "tenant": ..., "store": {...}, "registered":
            [job_id, ...], "removed": [job_id, ...]}``.

        Raises:
            RuntimeError: If the scheduler is not running.
            TenantError: If the tenant is not available.
        """
        if self._scheduler is None:
            raise RuntimeError("QSScheduler is not running")

        # Resolve the owner store first — every following step (job removal,
        # fetch, registration) is scoped to this one store only.
        store = self._registry.resolve(tenant)

        # Remove existing jobs for this slug in this store only (idempotent
        # re-register); never touches another owner's job for the same slug.
        removed = []
        for jid in self._slug_job_ids(slug, store=store):
            if self._scheduler.get_job(jid) is not None:
                self._scheduler.remove_job(jid)
                removed.append(jid)

        registered = []
        row = await self._fetch_slug_row(slug, tenant=tenant)
        if row is not None:
            qjob = self._register_query_row(row, store=store)
            if qjob:
                registered.append(qjob)
            cjob = self._register_cache_row(row, store=store)
            if cjob:
                registered.append(cjob)

        # Don't report a job as both removed and re-registered.
        removed = [r for r in removed if r not in registered]
        return {
            "slug": slug,
            "tenant": tenant,
            "store": {
                "database_namespace": store.database_namespace,
                "schema": store.schema,
                "table": store.table,
                "has_program_slug": store.has_program_slug,
            },
            "registered": registered,
            "removed": removed,
        }

    def setup(self, app: web.Application) -> None:
        """Register startup/shutdown hooks on the aiohttp app.

        Args:
            app: The aiohttp web application.
        """
        app.on_startup.append(self.startup)
        app.on_shutdown.append(self.shutdown)

    async def startup(self, app: web.Application) -> None:
        """Load schedulable jobs from every registry store, then start the scheduler.

        Replaces the old hardcoded ``public.queries`` read (AC-1): the
        definition repository and the already-discovered tenant registry
        are read from the app (published by ``QuerySource.qs_start()``,
        which the app's ``on_startup`` order guarantees runs first — see
        ``querysource/services.py`` and
        ``tests/tenants/test_tenant_bootstrap_lookup.py::
        test_startup_order_before_scheduler``), so discovery is always
        complete before any job is registered.

        Args:
            app: The aiohttp web application.
        """
        self.logger.info(
            "Starting QSScheduler (timezone=%s, coalesce=%s, max_instances=%s)",
            self._timezone,
            QS_SCHEDULER_COALESCE,
            QS_SCHEDULER_MAX_INSTANCES,
        )
        if not self._loop:
            self._loop = asyncio.get_event_loop()

        self._registry = app.get("qs_tenant_registry") or TenantRegistry()
        self._repository = app.get("qs_definition_repository")
        # FEAT-159: auth handler for sessionless delegated identities in scheduled multi jobs.
        self._auth = app.get("auth")
        if self._repository is None:
            self.logger.error(
                "QSScheduler: qs_definition_repository is not published on "
                "the app — QuerySource.qs_start() must run before scheduler "
                "startup. No scheduled jobs will be loaded."
            )

        # Create the scheduler
        self.logger.info("QSScheduler: creating AsyncIOScheduler instance")
        self._scheduler = self._create_scheduler()

        self._history = RunHistory.from_conf()
        if self._history is not None:
            # Jobs bind the writer at registration, so both stay in place even when the
            # store is down: each claim reconnects, and fails open with an alert.
            self._writer = HistoryWriter(self._history)
            self._writer.start()
            if not await self._prepare_history():
                self.logger.warning("QSScheduler: run history unavailable at startup; retrying in the background")
                self._history_retry = asyncio.get_running_loop().create_task(self._retry_prepare_history())
        # Registered even when the global provider is "none": a job may override it.
        self._alerts = AlertCallback(per_job=self._job_notify)
        self.add_notification_callback(self._alerts)

        # Discovery is already complete (see docstring); enumerate every
        # unique eligible physical store, falling back to just the
        # configured/legacy default when discovery found none.
        stores = self._registry.stores() or (self._registry.resolve(),)
        self.logger.info(
            "QSScheduler: loading schedulable queries from %d store(s)",
            len(stores),
        )
        total_query_count = 0
        total_cache_count = 0
        # Keyed on (physical store identity, slug) — NOT slug alone. A bare
        # slug key would collapse two DIFFERENT tenants' same-named queries
        # (e.g. both client_a.queries and client_b.queries defining
        # "daily_report") into "the same job", silently dropping every
        # store after the first that happens to share a slug name — a real
        # cross-tenant scheduling loss, not just a naming collision. "physical
        # aliases schedule once" (AC-2) means a single physical store
        # enumerated more than once (e.g. discovery yielding a duplicate
        # identity) is only scheduled once — it does not mean two distinct
        # tenant stores sharing a slug string collapse into one job.
        seen_store_slugs: set[tuple[str, str, str, str]] = set()

        if self._repository is not None:
            for store in stores:
                try:
                    rows = await self._repository.schedulable(store)
                except Exception as exc:
                    # A store/connection failure must not be mistaken for
                    # "no schedulable queries" — log and move on to the
                    # next store (AC-4).
                    self.logger.error(
                        "QSScheduler: failed to load from %s.%s: %s",
                        store.schema, store.table, exc,
                    )
                    continue
                self.logger.info(
                    "QSScheduler: fetched %d candidate row(s) from %s.%s",
                    len(rows), store.schema, store.table,
                )
                for row in rows:
                    slug = row.get("query_slug")
                    if not slug:
                        continue
                    store_slug_key = (
                        store.database_namespace, store.schema, store.table, slug,
                    )
                    if store_slug_key in seen_store_slugs:
                        continue
                    seen_store_slugs.add(store_slug_key)
                    if self._register_query_row(row, store=store) is not None:
                        total_query_count += 1
                    if self._register_cache_row(row, store=store) is not None:
                        total_cache_count += 1

        self.logger.info(
            f"QSScheduler loaded {total_query_count} scheduled query jobs "
            f"and {total_cache_count} cache refresh jobs "
            f"from {len(stores)} store(s)"
        )
        if self._alerts is not None:
            self._alerts.per_job = self._job_notify
        # Start the scheduler
        self._scheduler.add_listener(self._on_job_skipped, EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES)
        self._scheduler.start()
        self.logger.info(
            "QSScheduler started with %d active job(s)",
            len(self._scheduler.get_jobs()),
        )
        app["qs_scheduler"] = self

    async def _prepare_history(self) -> bool:
        """Create the history indexes and abandon runs left by dead local processes.

        Returns:
            False when the indexes could not be created.
        """
        if not await self._history.ensure_indexes():
            return False
        try:
            dead_pids = set()
            for pid in await self._history.running_pids():
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    dead_pids.add(pid)
                except PermissionError:
                    continue
            if dead_pids:
                self._writer.abandon_local(self._history.host, sorted(dead_pids))
        except Exception as exc:  # noqa: BLE001 - history is optional
            self.logger.warning("QSScheduler: could not abandon local runs: %s", exc)
        return True

    async def _retry_prepare_history(self) -> None:
        """Retry the history setup, with backoff, until it succeeds."""
        delay = _HISTORY_RETRY_INITIAL
        while True:
            await asyncio.sleep(delay)
            if await self._prepare_history():
                self.logger.info("QSScheduler: run history is available again")
                return
            delay = min(delay * 2, _HISTORY_RETRY_MAX)

    async def shutdown(self, app: web.Application) -> None:
        """Gracefully stop the scheduler.

        The scheduler no longer owns a database pool (TASK-729): every read
        goes through the app's shared ``qs_definition_repository``, whose
        connections are already loop-local, per-call, and closed by the
        repository itself — there is nothing scheduler-owned left to close.

        Args:
            app: The aiohttp web application.
        """
        if self._history_retry is not None:
            self._history_retry.cancel()
            # gather absorbs the task's cancellation, not a cancellation of shutdown() itself.
            await asyncio.gather(self._history_retry, return_exceptions=True)
        # Before the drain, so the "failed" updates of cancelled runs are flushed.
        await self._cancel_manual_runs()
        # Stop first: it cancels running jobs, and nothing new fires during the drain.
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=True)
            await self._wait_for_cancelled_runs()
            self.logger.info("QSScheduler stopped")
        if self._writer is not None:
            await self._writer.drain()
        if self._history is not None:
            await self._history.close()

    def add_notification_callback(self, callback: Callable) -> None:
        """Register a callback invoked on job errors.

        Args:
            callback: Callable with signature (job_id, slug, error) -> None.
        """
        self._notification_manager.add_callback(callback)
