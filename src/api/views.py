"""HTTP entry points."""

import logging
from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET

from src.api.presenters import present_system_health
from src.models.health import SystemHealth, SystemStatus
from src.monitoring.bootstrap import runtime
from src.services.status_aggregator import aggregate

logger = logging.getLogger(__name__)

#: 5xx means "this endpoint cannot tell you anything useful", not "a monitored
#: service is unhealthy" -- that detail belongs in the body. A partial outage
#: is still a successful, actionable report, so DEGRADED stays 2xx.
_STATUS_CODES = {
    SystemStatus.UP: HTTPStatus.OK,
    SystemStatus.DEGRADED: HTTPStatus.OK,
    SystemStatus.DOWN: HTTPStatus.SERVICE_UNAVAILABLE,
    SystemStatus.UNKNOWN: HTTPStatus.SERVICE_UNAVAILABLE,
}


@require_GET
def health(request: HttpRequest) -> JsonResponse:
    """Report the most recent snapshot of every monitored service.

    Reads in-memory state only: the response time of this endpoint is unrelated
    to the health, or the latency, of the services it reports on.
    """
    system_health = _current_system_health()
    response = JsonResponse(
        present_system_health(system_health),
        status=_STATUS_CODES[system_health.status],
    )
    # Health data is stale the moment it is cached.
    response.headers["Cache-Control"] = "no-store"
    return response


def _current_system_health() -> SystemHealth:
    store = runtime.store
    if store is None:
        logger.warning("health requested but monitoring is not running")
        return SystemHealth(status=SystemStatus.UNKNOWN, services=())
    return aggregate(store.snapshot())
