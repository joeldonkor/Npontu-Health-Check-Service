"""Probing of a single endpoint.

The checker knows how to turn one HTTP request into one `ServiceHealth`. It
does not know about scheduling, storage, or HTTP responses to our own clients —
that separation is what keeps it trivially testable.
"""

from datetime import UTC, datetime
from time import perf_counter

import httpx

from src.models.health import HealthStatus, ServiceHealth
from src.models.service import ServiceEndpoint


class HealthChecker:
    """Probes endpoints over an injected HTTP client.

    The client is a constructor dependency so tests can supply a mock transport
    and production can supply a pooled, connection-reusing client.
    """

    def __init__(self, client: httpx.AsyncClient, timeout_seconds: float) -> None:
        self._client = client
        self._timeout_seconds = timeout_seconds

    async def check(self, endpoint: ServiceEndpoint) -> ServiceHealth:
        """Probe one endpoint and describe the outcome.

        Never raises: any failure is reported as a DOWN result, because one
        unreachable dependency must not interrupt the monitoring cycle.
        """
        started = perf_counter()
        try:
            response = await self._client.get(
                endpoint.url, timeout=self._timeout_seconds
            )
        except Exception as exc:  # noqa: BLE001 - deliberately total
            return self._failure(endpoint, self._describe_failure(exc))

        elapsed_ms = self._elapsed_ms(started)
        if not response.is_success:
            return ServiceHealth(
                name=endpoint.name,
                status=HealthStatus.DOWN,
                last_checked=_utc_now(),
                response_time_ms=elapsed_ms,
                error=f"unexpected status {response.status_code}",
            )

        return ServiceHealth(
            name=endpoint.name,
            status=HealthStatus.UP,
            last_checked=_utc_now(),
            response_time_ms=elapsed_ms,
        )

    def _describe_failure(self, exc: Exception) -> str:
        """Translate a transport failure into a short, operator-readable cause."""
        match exc:
            case httpx.TimeoutException():
                return f"connection timeout after {self._timeout_seconds:g}s"
            case httpx.ConnectError():
                # httpx reports DNS failures and refused connections alike, and
                # its own message ("All connection attempts failed") hides which
                # one happened. The wrapped OS error is the operator-useful part.
                return f"connection failed: {_root_cause(exc)}"
            case httpx.HTTPError():
                return f"request failed: {exc}"
            case _:
                return f"unexpected error: {exc!r}"

    @staticmethod
    def _failure(endpoint: ServiceEndpoint, error: str) -> ServiceHealth:
        """A DOWN result with no response time, since no response arrived."""
        return ServiceHealth(
            name=endpoint.name,
            status=HealthStatus.DOWN,
            last_checked=_utc_now(),
            response_time_ms=None,
            error=error,
        )

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((perf_counter() - started) * 1000, 1)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _root_cause(exc: BaseException) -> BaseException:
    """Return the innermost exception behind a wrapped failure.

    Follows the cause/context chain and descends into exception groups: a host
    resolving to both IPv6 and IPv4 produces one failure per address, and the
    group's own message ("2 sub-exceptions") says nothing useful. The first
    member is representative -- every address failed, or there would be no
    error at all.

    Guards against self-referencing chains so a malformed exception cannot spin
    the monitoring loop.
    """
    seen: set[int] = {id(exc)}
    current = exc
    while (nested := _next_cause(current)) is not None:
        if id(nested) in seen:
            break
        seen.add(id(nested))
        current = nested
    return current


def _next_cause(exc: BaseException) -> BaseException | None:
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        return exc.exceptions[0]
    return exc.__cause__ or exc.__context__
