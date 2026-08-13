"""Reduction of per-service results into one system-wide status.

Pure functions over immutable input: no clock, no I/O, no configuration. That
makes the rules the easiest part of the system to test and to change.
"""

from collections.abc import Sequence

from src.models.health import HealthStatus, ServiceHealth, SystemHealth, SystemStatus


def aggregate(results: Sequence[ServiceHealth]) -> SystemHealth:
    """Combine per-service results into the payload the API exposes."""
    return SystemHealth(status=derive_system_status(results), services=tuple(results))


def derive_system_status(results: Sequence[ServiceHealth]) -> SystemStatus:
    """Summarise a set of service results.

    Rules, in order:
      * nothing to report               -> UNKNOWN
      * every service healthy           -> UP
      * every service failing           -> DOWN
      * nothing checked yet             -> UNKNOWN
      * anything else (partial failure,
        or partial knowledge)           -> DEGRADED

    A service still UNKNOWN alongside healthy ones counts as DEGRADED: we
    cannot claim the system is fully up while part of it is unverified.
    """
    if not results:
        return SystemStatus.UNKNOWN

    statuses = {result.status for result in results}
    uniform_status = {
        HealthStatus.UP: SystemStatus.UP,
        HealthStatus.DOWN: SystemStatus.DOWN,
        HealthStatus.UNKNOWN: SystemStatus.UNKNOWN,
    }
    if len(statuses) == 1:
        return uniform_status[statuses.pop()]
    return SystemStatus.DEGRADED
