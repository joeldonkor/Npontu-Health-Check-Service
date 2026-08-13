"""Integration tests for GET /health."""

import json

import pytest
from django.test import Client

from src.api import views
from src.models.health import HealthStatus
from src.models.service import ServiceEndpoint
from src.monitoring.store import HealthSnapshotStore
from tests.conftest import service_health

ENDPOINTS = [
    ServiceEndpoint(name="Service A", url="http://a.test"),
    ServiceEndpoint(name="Service B", url="http://b.test"),
]


class StubRuntime:
    """Stands in for the process-wide runtime the view reads from."""

    def __init__(self, store: HealthSnapshotStore | None) -> None:
        self.store = store


@pytest.fixture
def snapshot(monkeypatch):
    """Install a store holding the given results, and return the HTTP client."""

    def _install(results) -> Client:
        store = HealthSnapshotStore(ENDPOINTS)
        if results is not None:
            store.replace(results)
            monkeypatch.setattr(views, "runtime", StubRuntime(store))
        else:
            monkeypatch.setattr(views, "runtime", StubRuntime(None))
        return Client()

    return _install


def get_health(client: Client):
    response = client.get("/health")
    return response, json.loads(response.content)


def test_reports_every_service_in_the_documented_shape(snapshot):
    client = snapshot(
        [
            service_health(name="Service A", status=HealthStatus.UP),
            service_health(name="Service B", status=HealthStatus.DOWN),
        ]
    )

    response, payload = get_health(client)

    assert response.status_code == 200
    assert payload["overallStatus"] == "DEGRADED"
    assert payload["services"] == [
        {
            "name": "Service A",
            "status": "UP",
            "responseTimeMs": 12.5,
            "lastChecked": "2026-01-01T12:00:00Z",
            "error": None,
        },
        {
            "name": "Service B",
            "status": "DOWN",
            "responseTimeMs": None,
            "lastChecked": "2026-01-01T12:00:00Z",
            "error": "connection refused",
        },
    ]


@pytest.mark.parametrize(
    ("statuses", "expected_status", "expected_code"),
    [
        pytest.param([HealthStatus.UP, HealthStatus.UP], "UP", 200, id="all-healthy"),
        pytest.param(
            [HealthStatus.UP, HealthStatus.DOWN], "DEGRADED", 200, id="partial-outage"
        ),
        pytest.param(
            [HealthStatus.DOWN, HealthStatus.DOWN], "DOWN", 503, id="total-outage"
        ),
        pytest.param(
            [HealthStatus.UNKNOWN, HealthStatus.UNKNOWN],
            "UNKNOWN",
            503,
            id="before-first-cycle",
        ),
    ],
)
def test_maps_system_status_to_http_code(
    snapshot, statuses, expected_status, expected_code
):
    """5xx means we cannot report, not that a dependency is unhealthy."""
    client = snapshot(
        [service_health(name=f"Service {i}", status=s) for i, s in enumerate(statuses)]
    )

    response, payload = get_health(client)

    assert payload["overallStatus"] == expected_status
    assert response.status_code == expected_code


def test_reports_unknown_when_monitoring_is_not_running(snapshot):
    client = snapshot(None)

    response, payload = get_health(client)

    assert response.status_code == 503
    assert payload == {"overallStatus": "UNKNOWN", "services": []}


def test_is_never_cached(snapshot):
    client = snapshot([service_health(status=HealthStatus.UP)])

    response, _ = get_health(client)

    assert response.headers["Cache-Control"] == "no-store"


def test_rejects_methods_other_than_get(snapshot):
    client = snapshot([service_health(status=HealthStatus.UP)])

    assert client.post("/health").status_code == 405
