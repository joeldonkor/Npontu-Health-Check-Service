"""Periodic execution of health checks.

The monitor owns a daemon thread running its own asyncio event loop. Django's
request/response cycle is untouched: requests read a snapshot that this loop
refreshes in the background.
"""

import asyncio
import logging
import threading
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from time import perf_counter

from src.config.monitoring import MonitorSettings
from src.models.health import HealthStatus, ServiceHealth
from src.monitoring.store import HealthSnapshotStore
from src.services.protocols import EndpointProbe

#: Opens (and later closes) whatever resources probing needs, e.g. an HTTP
#: connection pool. It is a factory because those resources must be created
#: inside the monitor's event loop, not at wiring time.
ProbeFactory = Callable[[], AbstractAsyncContextManager[EndpointProbe]]

_THREAD_NAME = "health-monitor"
_LOOP_START_TIMEOUT_SECONDS = 5.0

logger = logging.getLogger(__name__)


class HealthMonitor:
    """Runs a check cycle for every configured service, on an interval."""

    def __init__(
        self,
        settings: MonitorSettings,
        store: HealthSnapshotStore,
        probe_factory: ProbeFactory,
    ) -> None:
        self._settings = settings
        self._store = store
        self._probe_factory = probe_factory

        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_running = threading.Event()
        self._stop_requested: asyncio.Event | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the background loop. Calling it twice is a no-op."""
        if self.is_running:
            return

        self._loop_running.clear()
        self._thread = threading.Thread(
            target=self._run_event_loop, name=_THREAD_NAME, daemon=True
        )
        self._thread.start()

    def stop(self, timeout_seconds: float = _LOOP_START_TIMEOUT_SECONDS) -> None:
        """Ask the loop to finish the current cycle and exit, then join it."""
        thread = self._thread
        if thread is None:
            return

        if self._loop_running.wait(timeout=timeout_seconds):
            self._request_stop()
        thread.join(timeout=timeout_seconds)
        self._thread = None

    def _request_stop(self) -> None:
        """Signal the asyncio event from this (foreign) thread."""
        loop, stop_requested = self._loop, self._stop_requested
        if loop is None or stop_requested is None:
            return
        loop.call_soon_threadsafe(stop_requested.set)

    def _run_event_loop(self) -> None:
        asyncio.run(self._monitor_until_stopped())

    async def _monitor_until_stopped(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_requested = asyncio.Event()
        self._loop_running.set()

        try:
            async with self._probe_factory() as probe:
                while not self._stop_requested.is_set():
                    await self._run_cycle(probe)
                    if await self._sleep_until_next_cycle():
                        break
        finally:
            self._loop_running.clear()

    async def _run_cycle(self, probe: EndpointProbe) -> None:
        """Probe every service concurrently and publish the results together.

        A cycle takes about as long as the slowest service, not the sum of all
        of them, and a failure inside the cycle never stops the monitor.
        """
        started = perf_counter()
        try:
            previous = self._store.snapshot()
            results = await asyncio.gather(
                *(probe.check(endpoint) for endpoint in self._settings.services)
            )
            self._store.replace(results)
        except Exception:  # noqa: BLE001 - the loop must outlive any single cycle
            logger.exception("health check cycle failed")
            return

        self._report_cycle(previous, results, round((perf_counter() - started) * 1000))

    @staticmethod
    def _report_cycle(
        previous: Sequence[ServiceHealth],
        results: Sequence[ServiceHealth],
        duration_ms: float,
    ) -> None:
        """Log what changed, not what happened.

        Failures are logged every cycle because a service that is still down is
        still news to whoever is paged. Successful checks are not: at one line
        per healthy service per cycle they would drown everything else.
        """
        previous_status = {result.name: result.status for result in previous}

        for result in results:
            if not result.is_up:
                logger.warning(
                    "health check failed",
                    extra={
                        "event": "check_failed",
                        "service": result.name,
                        "reason": result.error,
                    },
                )
            elif previous_status.get(result.name) is HealthStatus.DOWN:
                logger.info(
                    "service recovered",
                    extra={"event": "service_recovered", "service": result.name},
                )

        logger.debug(
            "check cycle complete",
            extra={
                "event": "cycle_complete",
                "services_up": sum(result.is_up for result in results),
                "services_total": len(results),
                "duration_ms": duration_ms,
            },
        )

    async def _sleep_until_next_cycle(self) -> bool:
        """Wait for the interval. Returns True if a stop was requested instead.

        Waiting on the stop event rather than sleeping blindly means shutdown is
        immediate instead of taking up to one full interval.
        """
        assert self._stop_requested is not None  # set before the loop starts
        try:
            await asyncio.wait_for(
                self._stop_requested.wait(), timeout=self._settings.interval_seconds
            )
        except TimeoutError:
            return False
        return True
