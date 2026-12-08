"""Jinja filters for dates, durations and status badges."""

from __future__ import annotations

from datetime import UTC, datetime

from flask import Flask

from .models import parse_time

RUN_STATUS_CLASS = {
    "succeeded": "ok",
    "failed": "err",
    "running": "busy",
    "accepted": "busy",
    "skipped": "muted",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | str | None) -> datetime | None:
    """Accept datetimes or RFC 3339 strings (e.g. label values) and normalize to UTC."""
    if isinstance(value, str):
        value = parse_time(value)
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def ago(value: datetime | str | None) -> str:
    """Relative time such as '5 min ago' or 'in 2 h'."""
    value = _as_utc(value)
    if value is None:
        return "–"

    delta = (_now() - value).total_seconds()
    future = delta < 0
    seconds = abs(delta)

    if seconds < 45:
        text = "a few seconds"
    elif seconds < 3600:
        text = f"{round(seconds / 60)} min"
    elif seconds < 86400:
        text = f"{round(seconds / 3600)} h"
    else:
        text = f"{round(seconds / 86400)} d"

    if text == "a few seconds":
        return "in a few seconds" if future else "just now"
    return f"in {text}" if future else f"{text} ago"


def timestamp(value: datetime | str | None) -> str:
    """Absolute UTC time for tooltips and detail views."""
    value = _as_utc(value)
    return value.strftime("%Y-%m-%d %H:%M:%S UTC") if value else ""


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"


def short_sha(value: str | None, length: int = 12) -> str:
    if not value:
        return ""
    # Keep human-readable refs (e.g. tags) intact, shorten hex digests only.
    head = value.removeprefix("sha256:")
    if len(head) > length and all(c in "0123456789abcdef" for c in head.lower()):
        return head[:length]
    return value


def run_class(status: str) -> str:
    return RUN_STATUS_CLASS.get(status, "muted")


def container_class(state: str, health: str = "", exit_code: int | None = None) -> str:
    if health == "unhealthy" or state in {"dead", "restarting"}:
        return "err"
    if health == "starting":
        return "busy"
    if state == "running":
        return "ok"
    if state == "exited" and exit_code not in (0, None):
        return "err"
    return "muted"


STATE_CLASS = {
    "running": "ok",
    "restarting": "err",
    "dead": "err",
    "paused": "busy",
    "removing": "busy",
}


def state_class(state: str) -> str:
    """Badge class for a container state in a project status summary."""
    return STATE_CLASS.get(state, "muted")


def register_filters(app: Flask) -> None:
    app.add_template_filter(ago)
    app.add_template_filter(timestamp)
    app.add_template_filter(duration)
    app.add_template_filter(short_sha)
    app.add_template_filter(run_class)
    app.add_template_filter(container_class)
    app.add_template_filter(state_class)
