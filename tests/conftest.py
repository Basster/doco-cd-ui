from __future__ import annotations

import base64

import pytest
import respx

from doco_ui import create_app
from doco_ui.config import Settings
from doco_ui.doco_client import DocoClient

DOCO_URL = "http://doco.test"
API_KEY = "ui-test-key"
USERNAME = "admin"
PASSWORD = "s3cret"

SECRET_ENV = "DATABASE_PASSWORD=hunter2"
SECRET_LABEL = "traefik.http.middlewares.auth.basicauth.users=admin:$apr1$secret"

PROJECTS = [
    {"Name": "web", "Status": "running(2)", "ConfigFiles": "/data/web/compose.yaml", "ID": "1"},
    {"Name": "old", "Status": "exited(1)", "Reason": "", "ID": "2"},
    {"Name": "mixed", "Status": "exited(1), running(2)", "ID": "3"},
]

CONTAINERS = [
    {
        "ID": "abc",
        "Name": "web-app-1",
        "Project": "web",
        "Service": "app",
        "Image": "ghcr.io/acme/app:1.2.3",
        "State": "running",
        "Status": "Up 3 hours",
        "Health": "healthy",
        "ExitCode": 0,
        "Networks": ["web_default"],
        "Labels": {
            "cd.doco.deployment.name": "web",
            "cd.doco.deployment.target.ref": "refs/heads/main",
            "cd.doco.deployment.target.sha": "0123456789abcdef0123456789abcdef01234567",
            "cd.doco.deployment.timestamp": "2026-12-08T10:00:00Z",
            "cd.doco.deployment.trigger": "poll",
            "cd.doco.source.url": "https://oauth2:glpat-TOKEN@gitlab.example.com/acme/web.git",
            "cd.doco.metadata.version": "v1.2.3",
            "secret.label": SECRET_LABEL,
            "env": SECRET_ENV,
        },
    }
]

# A project on the same host that doco-cd did not deploy: no cd.doco.* labels.
UNMANAGED_CONTAINERS = [
    {
        "ID": "def",
        "Name": "old-db-1",
        "Project": "old",
        "Service": "db",
        "Image": "postgres:17",
        "State": "exited",
        "Status": "Exited (1) 2 days ago",
        "ExitCode": 1,
        "Labels": {"com.docker.compose.project": "old"},
    }
]

RUNS = [
    {
        "job_id": "run-1",
        "status": "succeeded",
        "trigger": "poll",
        "repository": "github.com/acme/web",
        "revision": "0123456789abcdef0123456789abcdef01234567",
        "target": "main",
        "message": "deployed",
        "created_at": "2026-12-08T10:00:00Z",
        "started_at": "2026-12-08T10:00:01Z",
        "finished_at": "2026-12-08T10:00:31Z",
        "updated_at": "2026-12-08T10:00:31Z",
        "deployments": [{"stack": "web", "context": "default"}],
    },
    {
        "job_id": "run-2",
        "status": "failed",
        "trigger": "webhook",
        "repository": "github.com/acme/api",
        "revision": "fedcba9876543210fedcba9876543210fedcba98",
        "message": "compose up failed",
        "created_at": "2026-12-08T09:00:00Z",
        "started_at": "0001-01-01T00:00:00Z",
        "finished_at": "0001-01-01T00:00:00Z",
        "deployments": [],
    },
]

JOBS = [
    {
        "name": "backup",
        "stack": "web",
        "context": "default",
        "schedule": "0 3 * * *",
        "mode": "compose",
        "execution_mode": "one_off",
        "enabled": True,
        "valid": True,
        "next_run_at": "2099-01-01T03:00:00Z",
        "last_run_at": "2026-12-08T03:00:00Z",
        "last_run": RUNS[0],
    }
]

SYNC = {
    "time": "2026-12-08T10:00:00Z",
    "decision": {"allowed": False, "next_open": "2099-01-01T00:00:00Z", "windows": ["freeze"]},
    "windows": [
        {
            "name": "freeze",
            "kind": "deny",
            "schedule": "0 0 * * *",
            "duration": "24h",
            "timezone": "UTC",
            "active": True,
            "repositories": ["https://user:pw@github.com/acme/web"],
        }
    ],
}


def ok(content):
    return {"content": content, "job_id": "x"}


@pytest.fixture
def settings() -> Settings:
    return Settings(
        doco_url=DOCO_URL,
        api_key=API_KEY,
        docker_context=None,
        username=USERNAME,
        password=PASSWORD,
        auth_disabled=False,
        refresh_seconds=10,
        project_cache_seconds=60,
        request_timeout=2,
    )


@pytest.fixture
def doco():
    """respx router that fakes a healthy doco-cd with sample data."""
    with respx.mock(base_url=DOCO_URL, assert_all_mocked=True, assert_all_called=False) as router:
        router.get("/v1/health", name="health").respond(200, json=ok("healthy"))
        router.get("/v1/api/projects", name="projects").respond(200, json=ok(PROJECTS))
        router.get("/v1/api/project/web", name="project").respond(200, json=ok(CONTAINERS))
        router.get("/v1/api/project/old", name="project_old").respond(
            200, json=ok(UNMANAGED_CONTAINERS)
        )
        # Inspection of "mixed" fails, so whether doco-cd manages it stays unknown.
        router.get("/v1/api/project/mixed", name="project_mixed").respond(
            500, json={"error": "failed to inspect project"}
        )
        router.get("/v1/api/runs", name="runs").respond(200, json=ok(RUNS))
        router.get("/v1/api/run/run-1", name="run").respond(200, json=ok(RUNS[0]))
        router.get("/v1/api/jobs", name="jobs").respond(200, json=ok(JOBS))
        router.get("/v1/api/sync-windows", name="sync").respond(200, json=ok(SYNC))
        router.get("/v1/api/stacks", name="stacks").respond(
            500,
            json={"error": "failed to get stacks", "content": "This node is not a swarm manager."},
        )
        yield router


@pytest.fixture
def app(settings, doco):
    client = DocoClient(settings.doco_url, settings.api_key, timeout=settings.request_timeout)
    application = create_app(settings, client=client)
    application.testing = True
    return application


@pytest.fixture
def auth_headers() -> dict[str, str]:
    token = base64.b64encode(f"{USERNAME}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture
def http(app, auth_headers):
    """Flask test client that sends valid credentials."""
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = auth_headers["Authorization"]
    return client
