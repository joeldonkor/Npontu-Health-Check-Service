"""Abstractions shared between the monitoring and service layers."""

from typing import Protocol

from src.models.health import ServiceHealth
from src.models.service import ServiceEndpoint


class EndpointProbe(Protocol):
    """Anything able to report the health of one endpoint.

    The scheduler depends on this rather than on `HealthChecker`, so a test can
    substitute a stub and a future implementation (gRPC, TCP ping) can be
    dropped in without touching the scheduler.
    """

    async def check(self, endpoint: ServiceEndpoint) -> ServiceHealth: ...
