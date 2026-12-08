import httpx
import pytest

from .conftest import SECRET_ENV, SECRET_LABEL


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/runs",
        "/runs/run-1",
        "/projects",
        "/projects/web",
        "/stacks",
        "/jobs",
        "/sync-windows",
    ],
)
def test_pages_render(http, path):
    response = http.get(path)
    assert response.status_code == 200, response.text
    assert "<html" in response.text
    assert "htmx.min.js" in response.text


def test_nav_shows_brand_logo(http):
    html = http.get("/").text
    # Both theme variants in the nav; the light mark also serves as favicon.
    assert 'src="/static/vendor/doco-cd.svg"' in html
    assert 'src="/static/vendor/doco-cd-light.svg"' in html
    assert 'href="/static/vendor/doco-cd.svg"' in html


@pytest.mark.parametrize(
    "path",
    [
        "/partials/dashboard",
        "/partials/runs",
        "/partials/projects",
        "/partials/projects/web",
        "/partials/jobs",
        "/partials/sync-windows",
        "/partials/stacks",
    ],
)
def test_partials_are_fragments(http, path):
    response = http.get(path)
    assert response.status_code == 200
    assert "<html" not in response.text
    assert 'id="live"' in response.text


def test_live_region_polls_its_partial(http):
    html = http.get("/runs?status=failed").text
    assert 'hx-get="/partials/runs?status=failed"' in html
    assert 'hx-trigger="every 10s"' in html


def test_dashboard_content(http):
    html = http.get("/").text
    # "old" is not deployed by doco-cd; "mixed" is unknown and therefore counted.
    assert "2 <small>/ 2 running" in html
    assert "run-1" in html and "backup" in html
    assert "blocked" in html


def test_projects_show_only_doco_projects_by_default(http):
    html = http.get("/projects").text
    assert 'href="/projects/web"' in html
    assert 'href="/projects/mixed"' in html  # unknown status is shown, not hidden
    assert 'href="/projects/old"' not in html
    assert 'class="badge doco"' in html
    assert "1 project not deployed by doco-cd is hidden" in html
    assert 'hx-get="/partials/projects"' in html


def test_projects_show_all(http):
    html = http.get("/projects?show=all").text
    assert 'href="/projects/old"' in html
    assert "not deployed by doco-cd is hidden" not in html
    assert 'hx-get="/partials/projects?show=all"' in html
    assert '<option value="all" selected>' in html


def test_projects_unknown_show_param_falls_back_to_default(http):
    html = http.get("/projects?show=evil").text
    assert 'href="/projects/old"' not in html
    assert "evil" not in html


def test_run_filters_are_validated(http, doco):
    http.get("/runs?status=failed&trigger=evil")
    params = doco["runs"].calls.last.request.url.params
    assert params["status"] == "failed"
    assert "trigger" not in params


def test_project_detail_shows_metadata_without_secrets(http):
    html = http.get("/projects/web").text
    assert "refs/heads/main" in html
    assert "0123456789ab" in html
    assert "ghcr.io/acme/app:1.2.3" in html
    for secret in (SECRET_ENV, "hunter2", SECRET_LABEL, "apr1", "glpat-TOKEN"):
        assert secret not in html


def test_sync_windows_hide_repo_credentials(http):
    html = http.get("/sync-windows").text
    assert "github.com/acme/web" in html
    assert "user:pw" not in html


def test_stacks_without_swarm_show_hint(http):
    html = http.get("/stacks").text
    assert "not available" in html
    assert "not a swarm manager" in html


def test_forbidden_shows_permission_hint(http, doco):
    doco.get("/v1/api/projects").respond(403, json={"error": "forbidden"})
    html = http.get("/projects").text
    assert "projects:inspect" in html
    assert "inspect" in html


def test_unreachable_banner_on_dashboard(http, doco):
    for route in doco.routes:
        route.mock(side_effect=httpx.ConnectError("refused"))
    response = http.get("/")
    assert response.status_code == 200
    assert "doco-cd not reachable" in response.text


def test_missing_run_returns_404_page_but_200_partial(http, doco):
    doco.get("/v1/api/run/nope").respond(404, json={"error": "run not found"})
    assert http.get("/runs/nope").status_code == 404
    partial = http.get("/partials/runs/nope")
    assert partial.status_code == 200
    assert "Not found" in partial.text


def test_template_escapes_untrusted_values(http, doco):
    doco.get("/v1/api/run/run-x").respond(
        200,
        json={
            "content": {
                "job_id": "run-x",
                "status": "failed",
                "message": "<script>alert(1)</script>",
            }
        },
    )
    html = http.get("/runs/run-x").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_security_headers(http):
    response = http.get("/")
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"
