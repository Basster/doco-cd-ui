import pytest

from doco_ui.models import Project, parse_time, strip_userinfo


@pytest.mark.parametrize(
    ("status", "states", "running"),
    [
        ("running(2)", {"running": 2}, True),
        ("exited(1), running(2)", {"exited": 1, "running": 2}, True),
        ("created(1), exited(3)", {"created": 1, "exited": 3}, False),
        ("", {}, False),
        ("garbage", {}, False),
    ],
)
def test_project_states(status, states, running):
    project = Project.from_api({"Name": "p", "Status": status})
    assert project.states == states
    assert project.running is running


def test_parse_time_handles_go_zero_and_garbage():
    assert parse_time("0001-01-01T00:00:00Z") is None
    assert parse_time("nope") is None
    assert parse_time(None) is None
    assert parse_time("2026-12-08T10:00:00Z").year == 2026


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://user:tok@host.example/repo.git", "https://host.example/repo.git"),
        ("https://tok@host.example:8443/r", "https://host.example:8443/r"),
        ("https://host.example/r", "https://host.example/r"),
        ("github.com/acme/web", "github.com/acme/web"),
    ],
)
def test_strip_userinfo(url, expected):
    assert strip_userinfo(url) == expected
