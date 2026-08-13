"""Composition root for the monitoring subsystem.

This is the only module that knows which concrete implementations are used.
Everything else depends on constructor arguments or protocols, which is what
makes the pieces independently testable.
"""

import atexit
import logging
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import httpx

from src.config.monitoring import MonitorSettings, load_monitor_settings
from src.monitoring.scheduler import HealthMonitor
from src.monitoring.store import HealthSnapshotStore
from src.services.health_checker import HealthChecker

logger = logging.getLogger(__name__)


class MonitoringRuntime:
    """Holds the objects that live for the lifetime of the process.

    Django views are plain functions with no injection point of their own, so a
    single explicit runtime object is the pragmatic seam: the API layer asks it
    for the store instead of importing the scheduler.
    """

    def __init__(self) -> None:
        self._store: HealthSnapshotStore | None = None
        self._monitor: HealthMonitor | None = None

    @property
    def store(self) -> HealthSnapshotStore | None:
        """The snapshot store, or None if monitoring has not been started."""
        return self._store

    def start(self, env: Mapping[str, str]) -> None:
        """Load configuration, wire the monitor and start it. Idempotent.

        Raises:
            InvalidConfigurationError: propagated so a misconfigured process
                fails fast at startup instead of serving empty health data.
        """
        if self._monitor is not None:
            return

        settings = load_monitor_settings(env)
        logger.info(
            "monitor configuration loaded",
            extra={
                "event": "config_loaded",
                "services": [service.name for service in settings.services],
                "interval_seconds": settings.interval_seconds,
                "timeout_seconds": settings.timeout_seconds,
            },
        )

        self._store = HealthSnapshotStore(settings.services)
        self._monitor = HealthMonitor(
            settings=settings,
            store=self._store,
            probe_factory=lambda: http_probe(settings),
        )
        self._monitor.start()
        logger.info("health monitoring started", extra={"event": "startup"})

    def stop(self) -> None:
        """Stop the monitor if it is running. Safe to call more than once."""
        if self._monitor is None:
            return
        self._monitor.stop()
        self._monitor = None
        logger.info("health monitoring stopped", extra={"event": "shutdown"})


@asynccontextmanager
async def http_probe(settings: MonitorSettings) -> AsyncIterator[HealthChecker]:
    """Provide a checker backed by a pooled HTTP client.

    Redirects are not followed on purpose: a health endpoint that answers with
    a redirect is not answering, and silently chasing it would hide the change.
    """
    limits = httpx.Limits(max_connections=max(len(settings.services), 10))
    async with httpx.AsyncClient(limits=limits, follow_redirects=False) as client:
        yield HealthChecker(client, settings.timeout_seconds)


#: Process-wide runtime, started from the WSGI/ASGI entry points.
runtime = MonitoringRuntime()

AUTOSTART_KEY = "MONITOR_AUTOSTART"


def start_monitoring(env: Mapping[str, str] | None = None) -> None:
    """Start the process-wide monitor and arrange for it to be stopped.

    Called from the WSGI/ASGI entry points, so only processes that actually
    serve requests probe the monitored services.
    """
    env = os.environ if env is None else env
    if env.get(AUTOSTART_KEY, "true").strip().lower() != "true":
        logger.info("monitoring autostart disabled", extra={"event": "autostart_off"})
        return

    runtime.start(env)
    atexit.register(runtime.stop)
