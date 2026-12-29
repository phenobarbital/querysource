"""Scheduler jobstore handler — FEAT-100.

HTTP surface on top of QSScheduler's APScheduler jobstore.

Routes (registered in querysource/services.py when ENABLE_QS_SCHEDULER=True):
    GET    /api/v1/qs/scheduler/jobs            -> list all jobs
    GET    /api/v1/qs/scheduler/jobs/{job_id}   -> single job, or 404
    POST   /api/v1/qs/scheduler/jobs            -> sync a slug's job(s) live
    DELETE /api/v1/qs/scheduler/jobs/{job_id}   -> remove a job live
    PATCH  /api/v1/qs/scheduler/jobs/{job_id}   -> pause/resume a job live

The write verbs mutate the running APScheduler so schedules take effect
without a restart. The DB (public.queries) stays the source of truth:
startup rebuilds every job, and POST mirrors a single slug's row into the
live scheduler.

Note: Per-process visibility only. MemoryJobStore lives in the running
process — multiple QS instances each report (and mutate) their own jobs.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from aiohttp import web
from navigator.views import BaseView
from navigator_session import get_session

from querysource.auth import ResourceType
from querysource.auth.identity_tokens import user_id_from_session
from querysource.auth.request_gate import enforce_request_pbac
from querysource.queries.multi import definition_requires_scheduler_grant
from querysource.scheduler.history import HistoryUnavailable
from querysource.scheduler.scheduler import RunInProgress
from querysource.tenant_errors import TenantError
from querysource.tenants import QueryIdentity, TenantRegistry

if TYPE_CHECKING:
    from apscheduler.job import Job

    from querysource.scheduler import QSScheduler

logger = logging.getLogger("QS.SchedulerJobsView")


async def _session_user(request: web.Request) -> str | None:
    """Return the session user identifier when available."""
    try:
        user = user_id_from_session(await get_session(request, new=False))
        return str(user) if user is not None else None
    except Exception:  # noqa: BLE001
        return None


async def _apply_stored_pause(scheduler: QSScheduler, jobs: list, items: list[dict]) -> None:
    """Report ``paused`` from the stored definitions, which every worker shares."""
    reader = getattr(scheduler, "paused_job_ids", None)
    if reader is None:
        return
    paused = await reader(jobs)
    for item in items:
        if item["id"] in paused:
            item["paused"] = True
            item["next_run_time"] = None


def _kind_from_id(job_id: str) -> str:
    """Map job ID prefix to its kind.

    Recognizes both the legacy shape (``"query_<slug>"``, owned by the
    registry's configured default store) and the qsj2-qualified shape
    (``"qsj2-<kind>-<store digest>-<slug>"``, TASK-729) used for every
    other store — a non-default-store job must classify the same as a
    default-store one (AC-2's serialized records carry tenant/store
    identity, and an "unknown" kind for every tenant-owned job would
    defeat that).

    Args:
        job_id: APScheduler job ID, e.g. ``"query_foo"`` or
            ``"qsj2-query-a1b2c3d4e5f6-foo"``.

    Returns:
        One of ``"query"``, ``"multi"``, ``"cache"``, ``"unknown"``.
    """
    if job_id.startswith("qsj2-"):
        parts = job_id.split("-", 2)
        if len(parts) >= 2 and parts[1] in ("query", "multi", "cache"):
            return parts[1]
        return "unknown"
    if job_id.startswith("query_"):
        return "query"
    if job_id.startswith("multi_"):
        return "multi"
    if job_id.startswith("cache_"):
        return "cache"
    return "unknown"


class SchedulerJobsView(BaseView):
    """Class-based aiohttp view exposing the QSScheduler jobstore.

        GET     /api/v1/qs/scheduler/jobs            — list all jobs
        GET     /api/v1/qs/scheduler/jobs/{job_id}   — single job by ID
        POST    /api/v1/qs/scheduler/jobs            — sync a slug's job(s) live
        DELETE  /api/v1/qs/scheduler/jobs/{job_id}   — remove a job live
        PATCH   /api/v1/qs/scheduler/jobs/{job_id}   — pause/resume a job live

    Note: Per-process visibility only. MemoryJobStore lives in the running
    process — if multiple QS instances run with the scheduler enabled, each
    instance answers only for (and mutates) its own jobstore.
    """

    def _get_scheduler(self) -> QSScheduler | None:
        """Retrieve the QSScheduler instance from the app state.

        Returns:
            The QSScheduler stored in ``app["qs_scheduler"]``, or None if
            not present (e.g. during startup or if scheduler was not
            initialised).
        """
        return self.request.app.get("qs_scheduler")

    async def _enforce_scheduler_grant(self, slug: str, tenant: str | None) -> None:
        """Gate syncing a scheduled write-capable multi behind ``pg_admin`` (FEAT-160).

        Loads the stored definition the same way ``QSScheduler`` does: the
        store comes from ``app['qs_tenant_registry']`` (or a default
        ``TenantRegistry()``, as ``QSScheduler.startup`` falls back to) resolved
        with ``tenant``, and the row from ``app['qs_definition_repository']``.
        PBAC disabled, no repository, an unresolvable tenant, or a missing row
        return without a check, so ``register_slug`` reports exactly as
        before. Any other read failure is fail-closed (404).

        Args:
            slug: The query slug being synced.
            tenant: The validated tenant selector from the body (None = default).

        Raises:
            web.HTTPNotFound: When the stored definition needs the grant and
                the caller does not hold it, or the stored row cannot be read.
        """
        app = self.request.app
        if app.get("security") is None:
            return  # PBAC disabled: no stored-row read, no check
        repo = app.get("qs_definition_repository")
        if repo is None:
            return  # register_slug cannot read a row either: nothing is registered
        registry = app.get("qs_tenant_registry") or TenantRegistry()
        try:
            store = registry.resolve(tenant)
        except TenantError:
            return  # register_slug raises and reports the same TenantError
        try:
            loaded = await repo.get(QueryIdentity(store=store, slug=slug))
        except TenantError as exc:
            if exc.error_code == "query_not_found":
                return  # missing row: register_slug only removes jobs
            logger.warning(
                "Scheduler admin gate: cannot read slug '%s' (%s); denying", slug, exc
            )
            raise web.HTTPNotFound() from exc
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Scheduler admin gate: cannot read slug '%s' (%s); denying", slug, exc
            )
            raise web.HTTPNotFound() from exc
        runtime = loaded.runtime
        row = {
            "provider": getattr(runtime, "provider", None),
            "query_raw": getattr(runtime, "query_raw", None),
            "attributes": getattr(runtime, "attributes", None),
        }
        if definition_requires_scheduler_grant(row):
            await enforce_request_pbac(
                self.request,
                ResourceType.DATASOURCE,
                "pg_admin",
                "datasource:use",
                logger=logger,
            )

    def _serialize_job(self, job: Job) -> dict:
        """Include canonical owner/tenant identity from validated job kwargs; preserve current response fields.

        Args:
            job: An APScheduler ``Job`` instance.

        Returns:
            A dict with keys: ``id``, ``name``, ``kind``, ``slug``,
            ``next_run_time``, ``trigger``, ``coalesce``, ``max_instances``,
            ``misfire_grace_time``, ``pending``, and optionally ``owner``.
        """
        # APScheduler Job uses __slots__; some slots are only set after the
        # scheduler starts (e.g. next_run_time). Use getattr with a default
        # to avoid AttributeError when the scheduler is pending/unstarted.
        nrt = getattr(job, "next_run_time", None)
        trigger_cls_name = type(job.trigger).__name__  # e.g. "IntervalTrigger"
        # Strip the "Trigger" suffix and lowercase to get "interval" / "cron"
        trigger_type = trigger_cls_name.lower()
        trigger_type = trigger_type.removesuffix("trigger")

        slug: str | None = (job.kwargs or {}).get("slug")
        owner = (job.kwargs or {}).get("owner")

        result = {
            "id": job.id,
            "name": job.name,
            "kind": _kind_from_id(job.id),
            "slug": slug,
            "next_run_time": nrt.isoformat() if nrt is not None else None,
            "trigger": {
                "type": trigger_type,
                "repr": str(job.trigger),
            },
            "coalesce": bool(getattr(job, "coalesce", False)),
            "max_instances": int(getattr(job, "max_instances", 1)),
            "misfire_grace_time": getattr(job, "misfire_grace_time", None),
            "pending": bool(getattr(job, "pending", True)),
            "paused": nrt is None,
        }
        
        # Include canonical owner/tenant identity from validated job kwargs
        if owner is not None:
            result["owner"] = owner
            
        return result

    async def get(self) -> web.Response:
        """Handle GET requests for the scheduler jobs endpoint.

        Dispatches based on the presence of ``{job_id}`` in the URL:

        - ``GET /api/v1/qs/scheduler/jobs``            — list all jobs.
        - ``GET /api/v1/qs/scheduler/jobs/{job_id}``   — single job lookup.

        Returns:
            - **200** with the list envelope or single job dict.
            - **404** when ``job_id`` is provided but no matching job exists.
            - **503** when ``app["qs_scheduler"]`` is missing (e.g.
              mid-startup race between route registration and
              ``QSScheduler.startup``).
        """
        scheduler = self._get_scheduler()
        if scheduler is None:
            return self._unavailable_response()

        aps = scheduler._scheduler  # AsyncIOScheduler instance
        params = self.match_parameters(self.request)
        job_id = params.get("job_id")

        if job_id:
            job = aps.get_job(job_id) if aps is not None else None
            if job is None:
                logger.debug("Job '%s' not found in scheduler.", job_id)
                return self.json_response(
                    response={"error": f"Job '{job_id}' not found."},
                    status=404,
                )
            item = self._serialize_job(job)
            await _apply_stored_pause(scheduler, [job], [item])
            return self.json_response(response=item, status=200)

        # List all jobs
        jobs = aps.get_jobs() if aps is not None else []
        logger.debug("Listing %d scheduler job(s).", len(jobs))
        history = getattr(scheduler, "_history", None)
        history_available = history is not None
        last_runs = {}
        if history is not None:
            try:
                last_runs = await history.last_runs([job.id for job in jobs])
            except HistoryUnavailable:
                history_available = False
        serialized = [self._serialize_job(job) for job in jobs]
        await _apply_stored_pause(scheduler, jobs, serialized)
        for item in serialized:
            run = last_runs.get(item["id"])
            item["last_run"] = (
                {key: run.get(key) for key in (
                    "run_id", "status", "started_at", "finished_at", "duration_ms"
                )} if run else None
            )
        return self.json_response(
            response={
                "scheduler": {
                    "enabled": True,
                    "running": bool(aps.running) if aps is not None else False,
                    "timezone": str(scheduler._timezone),
                    "job_count": len(jobs),
                },
                "jobs": serialized,
                "history_available": history_available,
            },
            status=200,
        )

    def _unavailable_response(self) -> web.Response:
        """503 envelope used when the scheduler isn't in app state yet."""
        logger.warning(
            "scheduler endpoint called but 'qs_scheduler' is not in app state — "
            "scheduler may still be starting up."
        )
        return self.json_response(
            response={
                "error": (
                    "QSScheduler is not available yet — the scheduler is "
                    "enabled but the application has not finished starting up."
                ),
                "scheduler": {"enabled": True, "running": False},
            },
            status=503,
        )

    async def post(self) -> web.Response:
        """Register/sync a slug's scheduled job(s) into the live scheduler.

        Body: ``{"slug": "<query_slug>", "tenant": "<tenant_selector>"}``.

        Reads the slug's current ``public.queries`` row and (re)registers its
        query/multi/cache jobs without a restart. If the slug no longer has a
        scheduler definition, its jobs are removed. The DB row written by the
        slug-management API is the source of truth; this only mirrors it into
        the running scheduler.

        Returns:
            - **200** ``{status, slug, registered: [...], removed: [...]}``.
            - **400** when the body is not JSON or ``slug`` is missing.
            - **503** when the scheduler isn't available yet.
        """
        scheduler = self._get_scheduler()
        if scheduler is None:
            return self._unavailable_response()

        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            return self.json_response(
                response={"error": "Request body must be valid JSON."},
                status=400,
            )
        slug = body.get("slug") if isinstance(body, dict) else None
        if not slug or not isinstance(slug, str):
            return self.json_response(
                response={"error": "Body must include a non-empty 'slug' string."},
                status=400,
            )
            
        # Extract tenant selector from body. Matches
        # resolve_request_store's established selector-validation contract
        # (querysource/handlers/tenant.py): an omitted/None selector means
        # "use the configured default"; anything present must be a
        # non-empty string. Without this check a malformed selector (e.g.
        # "", a list, or a number) reached registry.resolve() unvalidated
        # and only failed deep inside it with a confusing TenantError that
        # the blanket `except Exception` below then collapsed to a generic
        # 500 — never the documented 400 for a malformed selector.
        tenant = body.get("tenant") if isinstance(body, dict) else None
        if tenant is not None and (not isinstance(tenant, str) or tenant == ""):
            return self.json_response(
                response={"error": "'tenant' must be a non-empty string or omitted."},
                status=400,
            )

        # FEAT-160: a scheduled write-capable multi needs pg_admin to be synced.
        await self._enforce_scheduler_grant(slug, tenant)

        try:
            result = await scheduler.register_slug(slug, tenant=tenant)
        except TenantError as exc:
            # Preserve the ownership error's own stable machine code
            # (tenant_not_available=404, tenant_store_unavailable=503, ...)
            # instead of collapsing every ownership failure to 500.
            logger.warning("Ownership error registering slug '%s': %s", slug, exc)
            return self.json_response(
                response={"error": str(exc)},
                status=exc.code,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Error registering slug '%s': %s", slug, exc)
            return self.json_response(
                response={"error": str(exc)},
                status=500,
            )
        return self.json_response(response={"status": "ok", **result}, status=200)

    async def delete(self) -> web.Response:
        """Remove a single job from the live scheduler.

        ``DELETE /api/v1/qs/scheduler/jobs/{job_id}``.

        Returns:
            - **200** ``{status: "removed", id}`` on success.
            - **400** when ``job_id`` is missing from the path.
            - **404** when no such job exists.
            - **503** when the scheduler isn't available yet.
        """
        scheduler = self._get_scheduler()
        if scheduler is None:
            return self._unavailable_response()

        job_id = self.match_parameters(self.request).get("job_id")
        if not job_id:
            return self.json_response(
                response={"error": "job_id is required in the path."},
                status=400,
            )
        if not scheduler.remove_job(job_id):
            return self.json_response(
                response={"error": f"Job '{job_id}' not found."},
                status=404,
            )
        return self.json_response(
            response={"status": "removed", "id": job_id},
            status=200,
        )

    async def patch(self) -> web.Response:
        """Pause or resume a live job.

        ``PATCH /api/v1/qs/scheduler/jobs/{job_id}`` with body
        ``{"action": "pause" | "resume"}``.

        Returns:
            - **200** ``{status: "paused"|"resumed", id}`` on success.
            - **400** when ``job_id`` or a valid ``action`` is missing.
            - **404** when no such job exists.
            - **503** when the scheduler isn't available yet.
        """
        scheduler = self._get_scheduler()
        if scheduler is None:
            return self._unavailable_response()

        job_id = self.match_parameters(self.request).get("job_id")
        if not job_id:
            return self.json_response(
                response={"error": "job_id is required in the path."},
                status=400,
            )
        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            return self.json_response(
                response={"error": "Request body must be valid JSON."},
                status=400,
            )
        action = body.get("action") if isinstance(body, dict) else None
        if action not in ("pause", "resume"):
            return self.json_response(
                response={"error": "Body 'action' must be 'pause' or 'resume'."},
                status=400,
            )
        user = await _session_user(self.request)
        if not await scheduler.set_job_paused_durable(
            job_id, action == "pause", user=user,
            reason=body.get("reason") if isinstance(body, dict) else None,
        ):
            return self.json_response(
                response={"error": f"Job '{job_id}' not found."},
                status=404,
            )
        return self.json_response(
            response={"status": f"{action}d", "id": job_id},
            status=200,
        )


class SchedulerRunsView(BaseView):
    """Read scheduler run history."""

    async def get(self) -> web.Response:
        """Return a run or a filtered page of runs."""
        scheduler = self.request.app.get("qs_scheduler")
        history = getattr(scheduler, "_history", None)
        if history is None:
            return self.json_response(response={"error_code": "history_unavailable"}, status=503)
        params = self.match_parameters(self.request)
        run_id = params.get("run_id")
        try:
            if run_id:
                run = await history.get_run(run_id)
                if run is None:
                    return self.json_response(response={"error": "Run not found."}, status=404)
                return self.json_response(response=run, status=200)
            query = self.request.query
            limit = min(int(query.get("limit", 50)), 200)
            offset = int(query.get("offset", 0))
            if limit < 1 or offset < 0:
                raise ValueError("Invalid pagination")
            since = datetime.fromisoformat(query["since"].replace("Z", "+00:00")) if query.get("since") else None
            until = datetime.fromisoformat(query["until"].replace("Z", "+00:00")) if query.get("until") else None
            runs, total = await history.list_runs(
                job_id=params.get("job_id") or query.get("job_id"), slug=query.get("slug"),
                status=query.get("status"), since=since, until=until, limit=limit, offset=offset,
            )
        except ValueError:
            return self.json_response(response={"error": "Invalid history filters."}, status=400)
        except HistoryUnavailable:
            return self.json_response(response={"error_code": "history_unavailable"}, status=503)
        return self.json_response(response={"runs": runs, "total": total, "limit": limit, "offset": offset}, status=200)


class SchedulerRunNowView(BaseView):
    """Start a manual scheduler run."""

    async def post(self) -> web.Response:
        """Run an existing job on demand."""
        scheduler = self.request.app.get("qs_scheduler")
        if scheduler is None:
            return self.json_response(response={"error_code": "history_unavailable"}, status=503)
        job_id = self.match_parameters(self.request).get("job_id")
        aps = scheduler._scheduler
        job = aps.get_job(job_id) if aps is not None else None
        if job is None:
            return self.json_response(response={"error": "Job not found."}, status=404)
        kwargs = job.kwargs or {}
        if _kind_from_id(job_id) == "multi" and kwargs.get("slug"):
            owner = kwargs.get("owner") or {}
            await SchedulerJobsView._enforce_scheduler_grant(self, kwargs["slug"], owner.get("schema"))
        try:
            ticket = await scheduler.run_now(job_id, user=await _session_user(self.request))
        except KeyError:
            return self.json_response(response={"error": "Job not found."}, status=404)
        except RunInProgress as exc:
            return self.json_response(response={"error_code": "run_in_progress", "run_id": exc.run_id}, status=409)
        except RuntimeError:
            return self.json_response(response={"error_code": "history_unavailable"}, status=503)
        return self.json_response(response={"run_id": ticket.run_id, "status": "running"}, status=202)
