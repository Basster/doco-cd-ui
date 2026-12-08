from collections import Counter

import pytest

from doco_ui.doco_client import DocoError
from doco_ui.managed import FAILURE_TTL_SECONDS, ManagedProjectDetector
from doco_ui.models import Container, Project

TTL = 60.0


def container(**deployment: str) -> Container:
    return Container(
        name="c",
        service="s",
        image="i",
        state="running",
        status="",
        health="",
        exit_code=None,
        deployment=deployment,
    )


class FakeInspect:
    """Stands in for DocoClient.project and counts the lookups per project."""

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.containers = {
            "web": [container(), container(deployment="web")],
            "old": [container()],
            "empty": [],
        }

    def __call__(self, name: str) -> list[Container]:
        self.calls[name] += 1
        if name not in self.containers:
            raise DocoError("doco-cd returned HTTP 500.")
        return self.containers[name]


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def inspect():
    return FakeInspect()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def detector(inspect, clock):
    return ManagedProjectDetector(inspect, ttl=TTL, clock=clock)


def projects(*names: str) -> list[Project]:
    return [Project(name=n, status="running(1)", reason="") for n in names]


def test_detects_doco_labels(detector):
    result = detector.annotate(projects("web", "old", "empty", "broken"))
    assert {p.name: p.managed for p in result} == {
        "web": True,
        "old": False,
        "empty": False,
        "broken": None,
    }


def test_keeps_order_and_fields(detector):
    result = detector.annotate(projects("old", "web"))
    assert [p.name for p in result] == ["old", "web"]
    assert result[0].status == "running(1)"


def test_caches_results_until_ttl_expires(detector, inspect, clock):
    detector.annotate(projects("web", "old"))
    detector.annotate(projects("web", "old"))
    assert inspect.calls == {"web": 1, "old": 1}

    clock.now += TTL + 1
    detector.annotate(projects("web", "old"))
    assert inspect.calls == {"web": 2, "old": 2}


def test_failed_lookups_are_cached_briefly(detector, inspect, clock):
    detector.annotate(projects("broken"))
    detector.annotate(projects("broken"))
    assert inspect.calls["broken"] == 1

    clock.now += FAILURE_TTL_SECONDS + 1
    assert detector.annotate(projects("broken"))[0].managed is None
    assert inspect.calls["broken"] == 2


def test_ttl_zero_disables_cache(inspect, clock):
    detector = ManagedProjectDetector(inspect, ttl=0, clock=clock)
    detector.annotate(projects("web", "broken"))
    detector.annotate(projects("web", "broken"))
    assert inspect.calls == {"web": 2, "broken": 2}


def test_empty_list_makes_no_lookups(detector, inspect):
    assert detector.annotate([]) == []
    assert not inspect.calls


@pytest.mark.parametrize(("managed", "expected"), [(True, True), (None, True), (False, False)])
def test_possibly_managed(managed, expected):
    project = Project(name="p", status="", reason="", managed=managed)
    assert project.possibly_managed is expected


def test_app_caches_lookups_across_requests(http, doco):
    # The app is configured with project_cache_seconds=60 (see conftest).
    http.get("/projects")
    http.get("/partials/projects")
    assert doco["project"].call_count == 1
    assert doco["project_mixed"].call_count == 1  # failure cached briefly, too
