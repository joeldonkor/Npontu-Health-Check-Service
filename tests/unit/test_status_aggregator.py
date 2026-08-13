"""Unit tests for reducing service results to one system status."""

import pytest

from src.models.health import HealthStatus, SystemStatus
from src.services.status_aggregator import aggregate, derive_system_status
from tests.conftest import service_health

UP, DOWN, UNKNOWN = HealthStatus.UP, HealthStatus.DOWN, HealthStatus.UNKNOWN


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        pytest.param([], SystemStatus.UNKNOWN, id="nothing-configured"),
        pytest.param([UP], SystemStatus.UP, id="single-service-up"),
        pytest.param([UP, UP, UP], SystemStatus.UP, id="all-up"),
        pytest.param([DOWN, DOWN], SystemStatus.DOWN, id="all-down"),
        pytest.param([UNKNOWN, UNKNOWN], SystemStatus.UNKNOWN, id="before-first-cycle"),
        pytest.param([UP, UP, DOWN], SystemStatus.DEGRADED, id="one-service-down"),
        pytest.param([UP, UNKNOWN], SystemStatus.DEGRADED, id="partial-knowledge"),
        pytest.param([DOWN, UNKNOWN], SystemStatus.DEGRADED, id="down-and-unchecked"),
    ],
)
def test_derives_system_status(statuses, expected):
    results = [service_health(name=f"Service {i}", status=s) for i, s in enumerate(statuses)]

    assert derive_system_status(results) is expected


def test_aggregate_preserves_every_service_in_order():
    results = [
        service_health(name="Service A", status=UP),
        service_health(name="Service B", status=DOWN),
    ]

    system_health = aggregate(results)

    assert system_health.status is SystemStatus.DEGRADED
    assert [service.name for service in system_health.services] == [
        "Service A",
        "Service B",
    ]
