"""In-memory store for the most recent health check results.

The monitoring thread writes; request threads read. The store therefore holds
the only mutable state in the system, and it is deliberately tiny: swap one
immutable tuple for another under a lock.
"""

import threading
from collections.abc import Iterable, Sequence

from src.models.health import ServiceHealth
from src.models.service import ServiceEndpoint


class HealthSnapshotStore:
    """Thread-safe holder of the latest snapshot.

    Reads never block on I/O, so serving `/health` costs a lock acquisition and
    a tuple copy regardless of how slow the monitored services are.
    """

    def __init__(self, endpoints: Sequence[ServiceEndpoint]) -> None:
        self._lock = threading.Lock()
        self._results: tuple[ServiceHealth, ...] = tuple(
            ServiceHealth.unknown(endpoint.name) for endpoint in endpoints
        )

    def replace(self, results: Iterable[ServiceHealth]) -> None:
        """Atomically publish the results of a completed cycle."""
        new_results = tuple(results)
        with self._lock:
            self._results = new_results

    def snapshot(self) -> tuple[ServiceHealth, ...]:
        """Return the latest results; never blocks on the monitored services."""
        with self._lock:
            return self._results
