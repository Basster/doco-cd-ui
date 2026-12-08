"""Pages and htmx partials.

Every resource is served twice: as a full page (``/runs``) and as an HTML
fragment (``/partials/runs``) that htmx polls to refresh the page in place.
Both render the same partial template, so pages also work without JavaScript.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from flask import Blueprint, current_app, render_template, request, url_for

from .doco_client import DocoClient, DocoError, DocoNotFound
from .managed import ManagedProjectDetector

bp = Blueprint("ui", __name__)

RUN_STATUSES = ["accepted", "running", "succeeded", "failed", "skipped"]
RUN_TRIGGERS = ["webhook", "poll", "scheduled_job", "mirror_compaction"]
ACTIVE_RUN_STATUSES = ("running", "accepted")


@dataclass
class Section:
    """Result of one API call: either data or a displayable error."""

    data: Any = None
    error: DocoError | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


NAV_SECTIONS = {
    "ui.run_detail": "ui.runs",
    "ui.project_detail": "ui.projects",
    "ui.stack_detail": "ui.stacks",
}


@bp.app_context_processor
def inject_nav_section() -> dict[str, str]:
    endpoint = request.endpoint or ""
    return {"nav_section": NAV_SECTIONS.get(endpoint, endpoint)}


def client() -> DocoClient:
    return current_app.extensions["doco_client"]


def managed_detector() -> ManagedProjectDetector:
    return current_app.extensions["managed_detector"]


def load(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Section:
    try:
        return Section(data=fn(*args, **kwargs))
    except DocoError as err:
        current_app.logger.warning("doco-cd request failed: %s %s", err.message, err.detail)
        return Section(error=err)


def load_projects() -> Section:
    """Compose projects, each annotated with whether doco-cd manages it."""
    section = load(client().projects)
    if section.ok:
        section.data = managed_detector().annotate(section.data)
    return section


def page_status(section: Section) -> int:
    """HTTP status for a full page: 404 when the requested resource is gone."""
    return 404 if isinstance(section.error, DocoNotFound) else 200


def first_deployment(section: Section) -> dict[str, str]:
    """doco-cd metadata of the first container or service that carries any."""
    if not section.ok:
        return {}
    return next((item.deployment for item in section.data if item.deployment), {})


def is_partial() -> bool:
    return request.path.startswith("/partials/")


def render(template: str, title: str, partial_url: str, status: int = 200, **context: Any):
    context.update(partial_url=partial_url, title=title)
    if is_partial():
        # htmx only swaps 2xx responses; errors are rendered inside the fragment.
        return render_template(template, **context), 200
    return render_template("page.html", template=template, **context), status


# -- health ------------------------------------------------------------------


@bp.get("/healthz")
def healthz():
    """Liveness of the UI process itself; does not query doco-cd."""
    return {"status": "ok"}


# -- dashboard ---------------------------------------------------------------


@bp.get("/")
@bp.get("/partials/dashboard", endpoint="dashboard_partial")
def dashboard():
    doco = client()
    health = load(doco.health)
    runs = load(doco.runs, limit=10)
    project_section = load_projects()
    jobs = load(doco.jobs)
    sync = load(doco.sync_windows)

    upcoming = []
    if jobs.ok:
        far_future = datetime.max.replace(tzinfo=UTC)
        upcoming = sorted(
            (j for j in jobs.data if j.enabled and j.next_run_at),
            key=lambda j: j.next_run_at or far_future,
        )[:5]

    # Aggregated for the template so the partial stays presentational.
    failed_runs = sum(1 for r in runs.data if r.status == "failed") if runs.ok else 0
    active_runs = sum(1 for r in runs.data if r.status in ACTIVE_RUN_STATUSES) if runs.ok else 0
    managed = [p for p in project_section.data if p.possibly_managed] if project_section.ok else []
    running_projects = sum(1 for p in managed if p.running)

    return render(
        "partials/dashboard.html",
        "Dashboard",
        url_for("ui.dashboard_partial"),
        health=health,
        runs=runs,
        projects=project_section,
        jobs=jobs,
        upcoming=upcoming,
        sync=sync,
        failed_runs=failed_runs,
        active_runs=active_runs,
        running_projects=running_projects,
        managed_count=len(managed),
    )


# -- runs --------------------------------------------------------------------


def _run_filters() -> dict[str, str]:
    status = request.args.get("status", "")
    trigger = request.args.get("trigger", "")
    return {
        "status": status if status in RUN_STATUSES else "",
        "trigger": trigger if trigger in RUN_TRIGGERS else "",
    }


@bp.get("/runs")
@bp.get("/partials/runs", endpoint="runs_partial")
def runs():
    filters = _run_filters()
    return render(
        "partials/runs.html",
        "Deployment runs",
        url_for("ui.runs_partial", **{k: v for k, v in filters.items() if v}),
        runs=load(client().runs, limit=100, **filters),
        filters=filters,
        statuses=RUN_STATUSES,
        triggers=RUN_TRIGGERS,
    )


@bp.get("/runs/<job_id>")
@bp.get("/partials/runs/<job_id>", endpoint="run_detail_partial")
def run_detail(job_id: str):
    run = load(client().run, job_id)
    return render(
        "partials/run_detail.html",
        f"Run {job_id}",
        url_for("ui.run_detail_partial", job_id=job_id),
        status=page_status(run),
        run=run,
        job_id=job_id,
    )


# -- projects ----------------------------------------------------------------


@bp.get("/projects")
@bp.get("/partials/projects", endpoint="projects_partial")
def projects():
    # Default: only projects deployed by doco-cd; ?show=all lists every project.
    show_all = request.args.get("show") == "all"
    project_section = load_projects()
    hidden = 0
    if project_section.ok and not show_all:
        visible = [p for p in project_section.data if p.possibly_managed]
        hidden = len(project_section.data) - len(visible)
        project_section.data = visible
    return render(
        "partials/projects.html",
        "Compose projects",
        url_for("ui.projects_partial", **({"show": "all"} if show_all else {})),
        projects=project_section,
        show_all=show_all,
        hidden=hidden,
    )


@bp.get("/projects/<name>")
@bp.get("/partials/projects/<name>", endpoint="project_detail_partial")
def project_detail(name: str):
    containers = load(client().project, name)
    return render(
        "partials/project_detail.html",
        f"Project {name}",
        url_for("ui.project_detail_partial", name=name),
        status=page_status(containers),
        name=name,
        containers=containers,
        deployment=first_deployment(containers),
    )


# -- stacks ------------------------------------------------------------------


@bp.get("/stacks")
@bp.get("/partials/stacks", endpoint="stacks_partial")
def stacks():
    return render(
        "partials/stacks.html",
        "Swarm stacks",
        url_for("ui.stacks_partial"),
        stacks=load(client().stacks),
    )


@bp.get("/stacks/<name>")
@bp.get("/partials/stacks/<name>", endpoint="stack_detail_partial")
def stack_detail(name: str):
    services = load(client().stack, name)
    return render(
        "partials/stack_detail.html",
        f"Stack {name}",
        url_for("ui.stack_detail_partial", name=name),
        status=page_status(services),
        name=name,
        services=services,
        deployment=first_deployment(services),
    )


# -- jobs & sync windows -----------------------------------------------------


@bp.get("/jobs")
@bp.get("/partials/jobs", endpoint="jobs_partial")
def jobs():
    return render(
        "partials/jobs.html",
        "Scheduled jobs",
        url_for("ui.jobs_partial"),
        jobs=load(client().jobs),
    )


@bp.get("/sync-windows")
@bp.get("/partials/sync-windows", endpoint="sync_windows_partial")
def sync_windows():
    return render(
        "partials/sync_windows.html",
        "Sync windows",
        url_for("ui.sync_windows_partial"),
        sync=load(client().sync_windows),
    )
