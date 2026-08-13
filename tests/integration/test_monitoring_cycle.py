"""Integration tests for the scheduler driving real checks over mocked HTTP."""

import threading
import time
from contextlib import asynccontextmanager

import httpx
import pytest

from src.config.monitoring import load_monitor_settings
from src.models.health import HealthStatus
from src.monitoring.scheduler import HealthMonitor
from src.monitoring.store import HealthSnapshotStore
from src.services.health_checker import HealthChecker

FAST_ENV = {
    "SERVICE_A": "http://healthy.test/health",
    "SERVICE_B": "http://broken.test/health",
    "HEALTH_CHECK_INTERVAL_SECONDS": "0.05",
    "HEALTH_CHECK_TIMEOUT_SECONDS": "1",
}


def respond_by_host(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200 if request.url.host == "healthy.test" else 503)


@pytest.fixture
def settings():
    return load_monitor_settings(FAST_ENV)


def probe_factory_for(handler, settings):
    @asynccontextmanager
    async def factory():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            yield HealthChecker(client, settings.timeout_seconds)

    return factory


def wait_until(predicate, timeout_seconds: float = 5.0) -> bool:
    """Poll instead of sleeping a fixed time, so tests are fast and stable."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def running_monitor(settings):
    """Start a monitor and guarantee it is stopped, even if a test fails."""
    monitors: list[HealthMonitor] = []

    def _start(handler) -> HealthSnapshotStore:
        store = HealthSnapshotStore(settings.services)
        monitor = HealthMonitor(settings, store, probe_factory_for(handler, settings))
        monitors.append(monitor)
        monitor.start()
        return store

    yield _start

    for monitor in monitors:
        monitor.stop()


def test_a_cycle_records_results_for_every_service(running_monitor):
    store = running_monitor(respond_by_host)

    assert wait_until(
        lambda: all(r.status is not HealthStatus.UNKNOWN for r in store.snapshot())
    ), "monitor never completed a full cycle"

    by_name = {result.name: result for result in store.snapshot()}
    assert by_name["Service A"].status is HealthStatus.UP
    assert by_name["Service B"].status is HealthStatus.DOWN
    assert by_name["Service B"].error == "unexpected status 503"


def test_one_failing_service_does_not_stop_the_others_being_checked(running_monitor):
    def only_b_explodes(request: httpx.Request) -> httpx.Response:
        if request.url.host == "broken.test":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200)

    store = running_monitor(only_b_explodes)

    assert wait_until(
        lambda: any(r.status is HealthStatus.UP for r in store.snapshot())
    ), "healthy service was never reported despite its neighbour failing"


def test_the_monitor_survives_a_probe_that_raises(settings):
    """A bug in probing must not silently end monitoring for the process."""
    cycles = threading.Semaphore(0)

    class BrokenProbe:
        async def check(self, endpoint):
            cycles.release()
            raise RuntimeError("probe is broken")

    @asynccontextmanager
    async def factory():
        yield BrokenProbe()

    store = HealthSnapshotStore(settings.services)
    monitor = HealthMonitor(settings, store, factory)
    monitor.start()
    try:
        assert cycles.acquire(timeout=2), "no cycle ran"
        assert cycles.acquire(timeout=2), "monitor stopped after the first failure"
        assert monitor.is_running
    finally:
        monitor.stop()


def test_stopping_ends_the_background_thread(running_monitor, settings):
    store = HealthSnapshotStore(settings.services)
    monitor = HealthMonitor(settings, store, probe_factory_for(respond_by_host, settings))

    monitor.start()
    assert monitor.is_running
    monitor.stop()

    assert not monitor.is_running
    assert not any(thread.name == "health-monitor" for thread in threading.enumerate())
