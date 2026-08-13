"""Translation of domain objects into the public JSON shape.

Keeping this separate from the view means the wire format can change without
touching routing, and the domain never grows serialisation concerns.
"""

from datetime import datetime
from typing import Any

from src.models.health import ServiceHealth, SystemHealth


def present_system_health(system_health: SystemHealth) -> dict[str, Any]:
    """Render the aggregate view using the camelCase keys clients expect."""
    return {
        "overallStatus": system_health.status.value,
        "services": [_present_service(service) for service in system_health.services],
    }


def _present_service(service: ServiceHealth) -> dict[str, Any]:
    return {
        "name": service.name,
        "status": service.status.value,
        "responseTimeMs": service.response_time_ms,
        "lastChecked": _iso8601(service.last_checked),
        "error": service.error,
    }


def _iso8601(moment: datetime | None) -> str | None:
    """Format as ISO 8601 with a `Z` suffix, the form clients parse reliably."""
    if moment is None:
        return None
    return moment.isoformat().replace("+00:00", "Z")
