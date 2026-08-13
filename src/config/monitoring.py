"""Loading and validation of monitor configuration.

Endpoints are discovered by convention: every environment variable named
`SERVICE_<SUFFIX>` is treated as one monitored endpoint. Adding a fourth
service is therefore a configuration change, not a code change.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

from src.config.exceptions import InvalidConfigurationError
from src.models.service import ServiceEndpoint
from src.utils.env import read_positive_float

SERVICE_KEY_PREFIX = "SERVICE_"
INTERVAL_KEY = "HEALTH_CHECK_INTERVAL_SECONDS"
TIMEOUT_KEY = "HEALTH_CHECK_TIMEOUT_SECONDS"

DEFAULT_INTERVAL_SECONDS = 15.0
DEFAULT_TIMEOUT_SECONDS = 5.0

ALLOWED_URL_SCHEMES = frozenset({"http", "https"})


@dataclass(frozen=True, slots=True)
class MonitorSettings:
    """Everything the monitor needs to run, validated and ready to use."""

    services: tuple[ServiceEndpoint, ...]
    interval_seconds: float
    timeout_seconds: float


def load_monitor_settings(env: Mapping[str, str]) -> MonitorSettings:
    """Build validated settings from an environment mapping.

    Raises:
        InvalidConfigurationError: if no services are defined, a URL is
            malformed, or an interval/timeout value is not a positive number.
    """
    services = _discover_services(env)
    if not services:
        raise InvalidConfigurationError(
            f"No monitored services configured. Define at least one "
            f"{SERVICE_KEY_PREFIX}* environment variable, e.g. "
            f"{SERVICE_KEY_PREFIX}A=http://localhost:5001"
        )

    return MonitorSettings(
        services=services,
        interval_seconds=read_positive_float(
            env, INTERVAL_KEY, DEFAULT_INTERVAL_SECONDS
        ),
        timeout_seconds=read_positive_float(
            env, TIMEOUT_KEY, DEFAULT_TIMEOUT_SECONDS
        ),
    )


def _discover_services(env: Mapping[str, str]) -> tuple[ServiceEndpoint, ...]:
    """Collect `SERVICE_*` entries in a stable, alphabetical order."""
    keys = sorted(key for key in env if key.startswith(SERVICE_KEY_PREFIX))
    return tuple(
        ServiceEndpoint(name=_display_name(key), url=_validated_url(key, env[key]))
        for key in keys
    )


def _display_name(env_key: str) -> str:
    """Humanise an environment variable name: `SERVICE_A` -> `Service A`."""
    return env_key.replace("_", " ").title()


def _validated_url(env_key: str, raw_url: str) -> str:
    url = raw_url.strip()
    parsed = urlparse(url)

    if parsed.scheme not in ALLOWED_URL_SCHEMES:
        raise InvalidConfigurationError(
            f"{env_key} must use one of {sorted(ALLOWED_URL_SCHEMES)}, got {url!r}."
        )
    if not parsed.netloc:
        raise InvalidConfigurationError(f"{env_key} is missing a host, got {url!r}.")

    return url
