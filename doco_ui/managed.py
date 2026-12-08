"""Detect which Compose projects doco-cd manages.

doco-cd's project list (``GET /projects``) carries no labels, so the only way
to tell doco-cd deployments apart from other Compose projects on the host is
to inspect each project's containers (``GET /project/{name}``) for doco-cd's
deployment labels. The API sends no cache headers, so the results are cached
in memory for a short time; otherwise every refresh of the polled project list
would issue one extra request per project.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from .doco_client import DocoError
from .models import Container, Project

log = logging.getLogger(__name__)

MAX_PARALLEL_LOOKUPS = 8
# Failed lookups are cached briefly so a project that cannot be inspected (or a
# hanging doco-cd) is not queried again on every poll of every open page.
FAILURE_TTL_SECONDS = 5.0

# Returns the containers of a Compose project, e.g. DocoClient.project.
InspectProject = Callable[[str], list[Container]]


class ManagedProjectDetector:
    """Sets ``Project.managed``, caching each answer for ``ttl`` seconds.

    Whether a project is managed only changes when doco-cd deploys or removes it,
    so a short delay is acceptable in exchange for far fewer API requests. A
    ``ttl`` of 0 disables the cache, including for failed lookups.

    Thread-safe: gunicorn serves requests from several threads per worker. All
    requests share one bounded thread pool for the lookups.
    """

    def __init__(
        self,
        inspect: InspectProject,
        ttl: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inspect = inspect
        self._ttl = ttl
        self._failure_ttl = min(ttl, FAILURE_TTL_SECONDS)
        self._clock = clock
        self._lock = threading.Lock()
        # name -> (expires_at, managed); managed is None for a failed lookup.
        self._cache: dict[str, tuple[float, bool | None]] = {}
        self._pool = ThreadPoolExecutor(MAX_PARALLEL_LOOKUPS, thread_name_prefix="doco-managed")

    def annotate(self, projects: list[Project]) -> list[Project]:
        """Return the projects with ``managed`` set; ``None`` where the lookup failed."""
        now = self._clock()
        with self._lock:
            known = {
                p.name: entry[1]
                for p in projects
                if (entry := self._cache.get(p.name)) and entry[0] > now
            }

        missing = [p.name for p in projects if p.name not in known]
        if missing:
            found = dict(zip(missing, self._pool.map(self._lookup, missing), strict=True))
            known.update(found)
            self._store(found, now)

        return [replace(p, managed=known.get(p.name)) for p in projects]

    def _store(self, found: dict[str, bool | None], now: float) -> None:
        with self._lock:
            # Drop expired entries so removed projects do not accumulate.
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            for name, managed in found.items():
                ttl = self._failure_ttl if managed is None else self._ttl
                if ttl > 0:
                    self._cache[name] = (now + ttl, managed)

    def _lookup(self, name: str) -> bool | None:
        try:
            containers = self._inspect(name)
        except DocoError as err:
            log.warning("cannot inspect project %r: %s", name, err.message)
            return None
        # Container.deployment holds only doco-cd labels (cd.doco.*).
        return any(c.deployment for c in containers)
