import httpx
import pytest
import respx

from doco_ui.doco_client import (
    DocoClient,
    DocoError,
    DocoForbidden,
    DocoNotFound,
    DocoUnauthorized,
    DocoUnreachable,
)

from .conftest import API_KEY, DOCO_URL, SECRET_ENV, SECRET_LABEL


@pytest.fixture
def client():
    return DocoClient(DOCO_URL, API_KEY, timeout=1)


def test_sends_api_key_and_parses_runs(client, doco):
    runs = client.runs(limit=10, status="failed")
    request = doco["runs"].calls.last.request
    assert request.headers["x-api-key"] == API_KEY
    assert request.url.params["limit"] == "10"
    assert request.url.params["status"] == "failed"
    assert "trigger" not in request.url.params  # empty filters are omitted
    assert [r.job_id for r in runs] == ["run-1", "run-2"]
    assert runs[0].duration_seconds == 30
    assert runs[1].started_at is None  # Go zero time


def test_docker_context_is_forwarded(doco):
    DocoClient(DOCO_URL, API_KEY, docker_context="remote").projects()
    assert doco["projects"].calls.last.request.url.params["context"] == "remote"


def test_project_details_drop_secrets(client, doco):
    (container,) = client.project("web")
    assert container.deployment["commit"].startswith("0123456789")
    assert container.deployment["source_url"] == "https://gitlab.example.com/acme/web.git"
    rendered = repr(container)
    assert SECRET_ENV not in rendered
    assert SECRET_LABEL not in rendered
    assert "glpat-TOKEN" not in rendered


def test_path_segments_are_encoded(client):
    with respx.mock(base_url=DOCO_URL) as router:
        route = router.get("/v1/api/project/a%2Fb").respond(200, json={"content": []})
        client.project("a/b")
        assert route.called


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, DocoUnauthorized), (403, DocoForbidden), (404, DocoNotFound), (500, DocoError)],
)
def test_error_mapping(client, status, error):
    with respx.mock(base_url=DOCO_URL) as router:
        router.get("/v1/api/jobs").respond(status, json={"error": "nope", "job_id": "1"})
        with pytest.raises(error) as info:
            client.jobs()
    assert info.value.detail == "nope"
    if error is DocoForbidden:
        assert info.value.permission == "jobs:read"


def test_unreachable(client):
    with respx.mock(base_url=DOCO_URL) as router:
        router.get("/v1/api/runs").mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(DocoUnreachable, match="not reachable"):
            client.runs()


def test_timeout(client):
    with respx.mock(base_url=DOCO_URL) as router:
        router.get("/v1/api/runs").mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(DocoUnreachable, match="in time"):
            client.runs()


def test_stacks_and_sync_windows(client):
    service = {
        "ID": "s1",
        "Spec": {
            "Name": "app_web",
            "Labels": {"cd.doco.deployment.target.sha": "abc", "com.secret": "x"},
            "TaskTemplate": {
                "ContainerSpec": {
                    "Image": "nginx:1@sha256:00",
                    "Env": [SECRET_ENV],
                    "Command": ["sh"],
                }
            },
            "Mode": {"Replicated": {"Replicas": 3}},
        },
    }
    with respx.mock(base_url=DOCO_URL) as router:
        router.get("/v1/api/stacks").respond(200, json={"content": {"app": [service]}})
        stacks = client.stacks()
    (svc,) = stacks["app"]
    assert (svc.name, svc.image, svc.mode, svc.replicas) == (
        "app_web",
        "nginx:1@sha256:00",
        "replicated",
        3,
    )
    assert svc.deployment == {"commit": "abc"}
    assert SECRET_ENV not in repr(svc)


def test_health_reports_unhealthy(client):
    with respx.mock(base_url=DOCO_URL) as router:
        router.get("/v1/health").respond(503, json={"error": "docker unreachable"})
        assert client.health() == (False, "docker unreachable")
