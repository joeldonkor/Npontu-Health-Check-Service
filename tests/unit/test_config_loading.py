"""Unit tests for turning environment variables into monitor settings."""

import pytest

from src.config.exceptions import InvalidConfigurationError
from src.config.monitoring import (
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    load_monitor_settings,
)

VALID_ENV = {
    "SERVICE_A": "http://localhost:5001/health",
    "SERVICE_B": "http://localhost:5002/health",
    "SERVICE_C": "https://example.test/health",
}


def test_discovers_every_service_variable():
    settings = load_monitor_settings(VALID_ENV)

    assert [service.name for service in settings.services] == [
        "Service A",
        "Service B",
        "Service C",
    ]


def test_adding_a_service_requires_no_code_change():
    settings = load_monitor_settings(VALID_ENV | {"SERVICE_D": "http://localhost:5004"})

    assert len(settings.services) == 4
    assert settings.services[-1].name == "Service D"


def test_ignores_unrelated_variables():
    settings = load_monitor_settings(VALID_ENV | {"DJANGO_DEBUG": "true", "PATH": "/usr"})

    assert len(settings.services) == 3


def test_orders_services_deterministically():
    reversed_env = dict(reversed(list(VALID_ENV.items())))

    assert [s.name for s in load_monitor_settings(reversed_env).services] == [
        "Service A",
        "Service B",
        "Service C",
    ]


def test_applies_defaults_when_tuning_is_absent():
    settings = load_monitor_settings(VALID_ENV)

    assert settings.interval_seconds == DEFAULT_INTERVAL_SECONDS
    assert settings.timeout_seconds == DEFAULT_TIMEOUT_SECONDS


def test_reads_configured_tuning_values():
    settings = load_monitor_settings(
        VALID_ENV
        | {"HEALTH_CHECK_INTERVAL_SECONDS": "30", "HEALTH_CHECK_TIMEOUT_SECONDS": "1.5"}
    )

    assert settings.interval_seconds == 30.0
    assert settings.timeout_seconds == 1.5


def test_rejects_an_empty_configuration():
    with pytest.raises(InvalidConfigurationError, match="No monitored services"):
        load_monitor_settings({})


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("localhost:5001", id="missing-scheme"),
        pytest.param("ftp://localhost:5001", id="unsupported-scheme"),
        pytest.param("http://", id="missing-host"),
        pytest.param("", id="empty"),
    ],
)
def test_rejects_malformed_urls(url):
    with pytest.raises(InvalidConfigurationError, match="SERVICE_A"):
        load_monitor_settings({"SERVICE_A": url})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("HEALTH_CHECK_INTERVAL_SECONDS", "0"),
        ("HEALTH_CHECK_INTERVAL_SECONDS", "-5"),
        ("HEALTH_CHECK_TIMEOUT_SECONDS", "not-a-number"),
    ],
)
def test_rejects_invalid_tuning_values(key, value):
    with pytest.raises(InvalidConfigurationError, match=key):
        load_monitor_settings(VALID_ENV | {key: value})
