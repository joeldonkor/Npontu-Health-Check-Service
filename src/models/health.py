"""Domain models describing health check outcomes."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class HealthStatus(StrEnum):
    """Status of a single monitored service."""

    UP = "UP"
    DOWN = "DOWN"
    #: Set before the first check cycle completes, so the API can distinguish
    #: "we have not looked yet" from "we looked and it failed".
    UNKNOWN = "UNKNOWN"


class SystemStatus(StrEnum):
    """Status of the monitored system as a whole.

    A separate vocabulary from `HealthStatus`: an individual service is never
    "degraded", but a system with one failing dependency is.
    """

    UP = "UP"
    DEGRADED = "DEGRADED"
    DOWN = "DOWN"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ServiceHealth:
    """The result of probing one endpoint at a point in time."""

    name: str
    status: HealthStatus
    #: None until the first cycle has probed this service.
    last_checked: datetime | None = None
    response_time_ms: float | None = None
    error: str | None = None

    @property
    def is_up(self) -> bool:
        return self.status is HealthStatus.UP

    @classmethod
    def unknown(cls, name: str) -> "ServiceHealth":
        """Placeholder used between process start and the first check cycle."""
        return cls(name=name, status=HealthStatus.UNKNOWN)


@dataclass(frozen=True, slots=True)
class SystemHealth:
    """The aggregate view returned by the API."""

    status: SystemStatus
    services: tuple[ServiceHealth, ...]
