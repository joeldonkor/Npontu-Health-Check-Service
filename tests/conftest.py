"""Shared fixtures and helpers."""

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from src.models.health import HealthStatus, ServiceHealth
from src.models.service import ServiceEndpoint


@pytest.fixture
def endpoint() -> ServiceEndpoint:
    return ServiceEndpoint(name="Service A", url="http://service-a.test/health")


@pytest.fixture
def client_factory() -> Callable[[Callable], httpx.AsyncClient]:
    """Build an httpx client whose responses are decided by `handler`.

    httpx's own MockTransport keeps these tests dependency-free while still
    exercising the real client, timeout and exception machinery.
    """

    def _build(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return _build


def service_health(
    name: str = "Service A",
    status: HealthStatus = HealthStatus.UP,
    **overrides,
) -> ServiceHealth:
    """Terse builder so tests state only the field under test."""
    unchecked = status is HealthStatus.UNKNOWN
    defaults = {
        "last_checked": None if unchecked else datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        "response_time_ms": 12.5 if status is HealthStatus.UP else None,
        "error": "connection refused" if status is HealthStatus.DOWN else None,
    }
    return ServiceHealth(name=name, status=status, **(defaults | overrides))
