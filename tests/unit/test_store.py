"""Unit tests for the snapshot store."""

import threading

from src.models.health import HealthStatus
from src.models.service import ServiceEndpoint
from src.monitoring.store import HealthSnapshotStore
from tests.conftest import service_health

ENDPOINTS = [
    ServiceEndpoint(name="Service A", url="http://a.test"),
    ServiceEndpoint(name="Service B", url="http://b.test"),
]


def test_starts_unknown_so_the_api_can_say_not_checked_yet():
    store = HealthSnapshotStore(ENDPOINTS)

    snapshot = store.snapshot()

    assert [result.name for result in snapshot] == ["Service A", "Service B"]
    assert all(result.status is HealthStatus.UNKNOWN for result in snapshot)
    assert all(result.last_checked is None for result in snapshot)


def test_replace_publishes_the_latest_cycle():
    store = HealthSnapshotStore(ENDPOINTS)

    store.replace([service_health(name="Service A", status=HealthStatus.UP)])

    assert [result.status for result in store.snapshot()] == [HealthStatus.UP]


def test_readers_never_observe_a_partial_cycle():
    """Snapshots must be whole cycles, not a mix of old and new results."""
    store = HealthSnapshotStore(ENDPOINTS)
    up_cycle = [service_health(name=name, status=HealthStatus.UP) for name in ("A", "B")]
    down_cycle = [
        service_health(name=name, status=HealthStatus.DOWN) for name in ("A", "B")
    ]
    stop = threading.Event()

    def write_alternating_cycles() -> None:
        while not stop.is_set():
            store.replace(up_cycle)
            store.replace(down_cycle)

    writer = threading.Thread(target=write_alternating_cycles)
    writer.start()
    try:
        for _ in range(2_000):
            statuses = {result.status for result in store.snapshot()}
            assert len(statuses) == 1, "snapshot mixed results from two cycles"
    finally:
        stop.set()
        writer.join()
