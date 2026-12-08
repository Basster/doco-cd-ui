"""Thin, read-only client for the doco-cd REST API (``/v1/api``)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from .models import Container, Project, Run, ScheduledJob, Service, SyncReport

API_PATH = "/v1/api"
HEALTH_PATH = "/v1/health"


class DocoError(Exception):
    """Base error; ``message`` is safe to show in the UI."""

    kind = "error"

    def __init__(self, message: str, status: int | None = None, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.detail = detail


class DocoUnreachable(DocoError):
    kind = "unreachable"


class DocoUnauthorized(DocoError):
    kind = "unauthorized"


class DocoForbidden(DocoError):
    kind = "forbidden"

    def __init__(self, permission: str, detail: str = "") -> None:
        super().__init__(
            f"The API key lacks the permission {permission!r}.", status=403, detail=detail
        )
        self.permission = permission


class DocoNotFound(DocoError):
    kind = "not_found"


class DocoClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        docker_context: str | None = None,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url
        self.docker_context = docker_context
        self._http = httpx.Client(
            base_url=base_url,
            headers={"x-api-key": api_key, "accept": "application/json"},
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
        )

    def close(self) -> None:
        self._http.close()

    # -- low level --------------------------------------------------------

    def _request(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        try:
            return self._http.get(path, params={k: v for k, v in (params or {}).items() if v})
        except httpx.TimeoutException as err:
            raise DocoUnreachable(
                f"doco-cd at {self.base_url} did not respond in time.", detail=str(err)
            ) from err
        except httpx.HTTPError as err:
            raise DocoUnreachable(
                f"doco-cd is not reachable at {self.base_url}.", detail=str(err)
            ) from err

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text.strip()[:500]

        if isinstance(body, dict):
            parts = [str(body.get(k)) for k in ("error", "content") if body.get(k)]
            return ": ".join(parts)[:500]

        return ""

    def _get(
        self, path: str, permission: str, params: dict[str, Any] | None = None, context=True
    ) -> Any:
        params = dict(params or {})
        if context and self.docker_context:
            params["context"] = self.docker_context

        response = self._request(API_PATH + path, params)

        if response.status_code == 200:
            try:
                body = response.json()
            except ValueError as err:
                raise DocoError(
                    "doco-cd returned an invalid response.", status=200, detail=str(err)
                ) from err
            return body.get("content") if isinstance(body, dict) else None

        detail = self._error_detail(response)

        if response.status_code == 401:
            raise DocoUnauthorized(
                "doco-cd rejected the API key (DOCO_API_KEY).", status=401, detail=detail
            )
        if response.status_code == 403:
            raise DocoForbidden(permission, detail=detail)
        if response.status_code == 404:
            raise DocoNotFound("Not found.", status=404, detail=detail)

        raise DocoError(
            f"doco-cd returned HTTP {response.status_code}.",
            status=response.status_code,
            detail=detail,
        )

    # -- endpoints --------------------------------------------------------

    def health(self) -> tuple[bool, str]:
        """Return (healthy, message). Never raises for HTTP errors."""
        response = self._request(HEALTH_PATH)
        if response.status_code == 200:
            return True, "healthy"
        return False, self._error_detail(response) or f"HTTP {response.status_code}"

    def runs(self, limit: int = 50, status: str = "", trigger: str = "") -> list[Run]:
        content = self._get(
            "/runs",
            "runs:read",
            {"limit": limit, "status": status, "trigger": trigger},
            context=False,
        )
        return [Run.from_api(r) for r in content or [] if isinstance(r, dict)]

    def run(self, job_id: str) -> Run:
        content = self._get(f"/run/{_segment(job_id)}", "runs:read", context=False)
        if not isinstance(content, dict):
            raise DocoNotFound("Run not found.", status=404)
        return Run.from_api(content)

    def projects(self, include_inactive: bool = True) -> list[Project]:
        content = self._get(
            "/projects", "projects:inspect", {"all": "true" if include_inactive else ""}
        )
        projects = [Project.from_api(p) for p in content or [] if isinstance(p, dict)]
        return sorted(projects, key=lambda p: p.name)

    def project(self, name: str) -> list[Container]:
        content = self._get(f"/project/{_segment(name)}", "projects:inspect")
        containers = [Container.from_api(c) for c in content or [] if isinstance(c, dict)]
        return sorted(containers, key=lambda c: (c.service, c.name))

    def stacks(self) -> dict[str, list[Service]]:
        content = self._get("/stacks", "stacks:inspect")
        if not isinstance(content, dict):
            return {}
        return {
            name: [Service.from_api(s) for s in services or [] if isinstance(s, dict)]
            for name, services in sorted(content.items())
        }

    def stack(self, name: str) -> list[Service]:
        content = self._get(f"/stack/{_segment(name)}", "stacks:inspect")
        services = [Service.from_api(s) for s in content or [] if isinstance(s, dict)]
        return sorted(services, key=lambda s: s.name)

    def jobs(self) -> list[ScheduledJob]:
        content = self._get("/jobs", "jobs:read")
        jobs = [ScheduledJob.from_api(j) for j in content or [] if isinstance(j, dict)]
        return sorted(jobs, key=lambda j: (j.stack, j.name))

    def sync_windows(self) -> SyncReport:
        content = self._get("/sync-windows", "sync_windows:read")
        return SyncReport.from_api(content if isinstance(content, dict) else {})


def _segment(value: str) -> str:
    """Encode a single path segment so names cannot escape the intended route."""
    return quote(value, safe="")
