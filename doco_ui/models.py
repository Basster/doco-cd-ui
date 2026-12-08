"""View models built from doco-cd API responses.

Project and stack inspection in doco-cd returns raw Docker data (labels,
environment, commands, mounts) that can contain secrets. Every model here
copies only an explicit allowlist of fields. Never pass raw API payloads to
templates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

# doco-cd labels that are safe and useful to show. See
# internal/docker/labels.go in doco-cd.
LABEL_ALLOWLIST: dict[str, str] = {
    "cd.doco.deployment.name": "deployment",
    "cd.doco.deployment.timestamp": "deployed_at",
    "cd.doco.deployment.target.ref": "ref",
    "cd.doco.deployment.target.sha": "commit",
    "cd.doco.deployment.trigger": "trigger",
    "cd.doco.deployment.compose.sha": "compose_sha",
    "cd.doco.source": "source_type",
    "cd.doco.source.name": "source_name",
    "cd.doco.source.url": "source_url",
    "cd.doco.metadata.version": "doco_version",
}


def parse_time(value: Any) -> datetime | None:
    """Parse an RFC 3339 timestamp; Go zero times and empty values become None."""
    if not value or not isinstance(value, str):
        return None

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None

    return None if parsed.year <= 1 else parsed


def strip_userinfo(url: str) -> str:
    """Remove credentials from a URL such as https://user:token@host/repo."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""

    if parts.username is None and parts.password is None:
        return url

    netloc = parts.hostname or ""
    if parts.port:
        netloc = f"{netloc}:{parts.port}"

    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def doco_labels(labels: Any) -> dict[str, str]:
    if not isinstance(labels, dict):
        return {}

    result = {
        key: str(labels[label]) for label, key in LABEL_ALLOWLIST.items() if labels.get(label)
    }

    if "source_url" in result:
        result["source_url"] = strip_userinfo(result["source_url"])

    if "deployed_at" in result:
        parsed = parse_time(result["deployed_at"])
        result["deployed_at"] = parsed.isoformat() if parsed else result["deployed_at"]

    return result


_STATE_COUNT = re.compile(r"(?P<state>[a-z]+)\((?P<count>\d+)\)")


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


@dataclass(frozen=True)
class RunTarget:
    stack: str
    context: str


@dataclass(frozen=True)
class Run:
    job_id: str
    status: str
    trigger: str
    repository: str
    target: str
    revision: str
    message: str
    created_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    deployments: list[RunTarget] = field(default_factory=list)

    @property
    def duration_seconds(self) -> float | None:
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Run:
        return cls(
            job_id=_str(data.get("job_id")),
            status=_str(data.get("status")),
            trigger=_str(data.get("trigger")),
            repository=strip_userinfo(_str(data.get("repository"))),
            target=_str(data.get("target")),
            revision=_str(data.get("revision")),
            message=_str(data.get("message")),
            created_at=parse_time(data.get("created_at")),
            started_at=parse_time(data.get("started_at")),
            finished_at=parse_time(data.get("finished_at")),
            deployments=[
                RunTarget(stack=_str(d.get("stack")), context=_str(d.get("context")))
                for d in data.get("deployments") or []
                if isinstance(d, dict)
            ],
        )


@dataclass(frozen=True)
class Project:
    name: str
    status: str
    reason: str

    @property
    def states(self) -> dict[str, int]:
        """Container counts per state, parsed from e.g. 'exited(1), running(2)'."""
        result: dict[str, int] = {}
        for part in self.status.split(","):
            match = _STATE_COUNT.fullmatch(part.strip())
            if match:
                result[match["state"]] = result.get(match["state"], 0) + int(match["count"])
        return result

    @property
    def running(self) -> bool:
        return self.states.get("running", 0) > 0

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Project:
        return cls(
            name=_str(data.get("Name")),
            status=_str(data.get("Status")),
            reason=_str(data.get("Reason")),
        )


@dataclass(frozen=True)
class Container:
    name: str
    service: str
    image: str
    state: str
    status: str
    health: str
    exit_code: int | None
    deployment: dict[str, str]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Container:
        exit_code = data.get("ExitCode")
        return cls(
            name=_str(data.get("Name")),
            service=_str(data.get("Service")),
            image=_str(data.get("Image")),
            state=_str(data.get("State")),
            status=_str(data.get("Status")),
            health=_str(data.get("Health")),
            exit_code=exit_code if isinstance(exit_code, int) else None,
            deployment=doco_labels(data.get("Labels")),
        )


@dataclass(frozen=True)
class Service:
    name: str
    image: str
    mode: str
    replicas: int | None
    deployment: dict[str, str]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Service:
        spec = data.get("Spec") if isinstance(data.get("Spec"), dict) else {}
        task = spec.get("TaskTemplate") if isinstance(spec.get("TaskTemplate"), dict) else {}
        container = task.get("ContainerSpec") if isinstance(task.get("ContainerSpec"), dict) else {}
        mode_spec = spec.get("Mode") if isinstance(spec.get("Mode"), dict) else {}

        mode, replicas = "", None
        if isinstance(mode_spec.get("Replicated"), dict):
            mode = "replicated"
            raw = mode_spec["Replicated"].get("Replicas")
            replicas = raw if isinstance(raw, int) else None
        elif "Global" in mode_spec:
            mode = "global"
        elif isinstance(mode_spec.get("ReplicatedJob"), dict):
            mode = "replicated-job"
        elif "GlobalJob" in mode_spec:
            mode = "global-job"

        return cls(
            name=_str(spec.get("Name")),
            image=_str(container.get("Image")),
            mode=mode,
            replicas=replicas,
            deployment=doco_labels(spec.get("Labels")),
        )


@dataclass(frozen=True)
class ScheduledJob:
    name: str
    stack: str
    context: str
    repository: str
    schedule: str
    schedule_error: str
    mode: str
    execution_mode: str
    status: str
    enabled: bool
    valid: bool
    skip_running: bool
    timeout: str
    last_run_at: datetime | None
    next_run_at: datetime | None
    last_run: Run | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> ScheduledJob:
        last_run = data.get("last_run")
        return cls(
            name=_str(data.get("name")),
            stack=_str(data.get("stack")),
            context=_str(data.get("context")),
            repository=strip_userinfo(_str(data.get("repository"))),
            schedule=_str(data.get("schedule")),
            schedule_error=_str(data.get("schedule_error")),
            mode=_str(data.get("mode")),
            execution_mode=_str(data.get("execution_mode")),
            status=_str(data.get("status")),
            enabled=bool(data.get("enabled")),
            valid=bool(data.get("valid")),
            skip_running=bool(data.get("skip_running")),
            timeout=_str(data.get("timeout")),
            last_run_at=parse_time(data.get("last_run_at")),
            next_run_at=parse_time(data.get("next_run_at")),
            last_run=Run.from_api(last_run) if isinstance(last_run, dict) else None,
        )


@dataclass(frozen=True)
class SyncWindow:
    name: str
    kind: str
    schedule: str
    duration: str
    timezone: str
    active: bool
    manual_sync: bool
    active_since: datetime | None
    active_until: datetime | None
    next_start: datetime | None
    repositories: list[str]
    deployments: list[str]
    contexts: list[str]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> SyncWindow:
        def strings(key: str) -> list[str]:
            return [str(v) for v in data.get(key) or [] if isinstance(v, str)]

        return cls(
            name=_str(data.get("name")),
            kind=_str(data.get("kind")),
            schedule=_str(data.get("schedule")),
            duration=_str(data.get("duration")),
            timezone=_str(data.get("timezone")),
            active=bool(data.get("active")),
            manual_sync=bool(data.get("manual_sync")),
            active_since=parse_time(data.get("active_since")),
            active_until=parse_time(data.get("active_until")),
            next_start=parse_time(data.get("next_start")),
            repositories=[strip_userinfo(r) for r in strings("repositories")],
            deployments=strings("deployments"),
            contexts=strings("contexts"),
        )


@dataclass(frozen=True)
class SyncReport:
    time: datetime | None
    allowed: bool
    manual_override: bool
    next_open: datetime | None
    blocking_windows: list[str]
    windows: list[SyncWindow]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> SyncReport:
        decision = data.get("decision") if isinstance(data.get("decision"), dict) else {}
        return cls(
            time=parse_time(data.get("time")),
            allowed=bool(decision.get("allowed", True)),
            manual_override=bool(decision.get("manual_override")),
            next_open=parse_time(decision.get("next_open")),
            blocking_windows=[str(w) for w in decision.get("windows") or []],
            windows=[
                SyncWindow.from_api(w) for w in data.get("windows") or [] if isinstance(w, dict)
            ],
        )
