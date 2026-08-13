"""Unit tests for probing a single endpoint."""

import httpx
import pytest

from src.models.health import HealthStatus
from src.services.health_checker import HealthChecker

TIMEOUT_SECONDS = 2.5


async def check_against(client_factory, endpoint, handler):
    async with client_factory(handler) as client:
        return await HealthChecker(client, TIMEOUT_SECONDS).check(endpoint)


async def test_reports_up_for_a_successful_response(client_factory, endpoint):
    result = await check_against(
        client_factory, endpoint, lambda request: httpx.Response(200)
    )

    assert result.status is HealthStatus.UP
    assert result.name == endpoint.name
    assert result.error is None
    assert result.response_time_ms is not None
    assert result.last_checked is not None


@pytest.mark.parametrize("status_code", [200, 201, 204, 299])
async def test_treats_any_2xx_as_healthy(client_factory, endpoint, status_code):
    result = await check_against(
        client_factory, endpoint, lambda request: httpx.Response(status_code)
    )

    assert result.status is HealthStatus.UP


@pytest.mark.parametrize("status_code", [301, 400, 404, 500, 503])
async def test_treats_non_2xx_as_down(client_factory, endpoint, status_code):
    """Redirects included: an endpoint that redirects is not answering."""
    result = await check_against(
        client_factory, endpoint, lambda request: httpx.Response(status_code)
    )

    assert result.status is HealthStatus.DOWN
    assert result.error == f"unexpected status {status_code}"


async def test_records_response_time_for_a_failed_response(client_factory, endpoint):
    """A 5xx still completed a round trip, so the measurement is real."""
    result = await check_against(
        client_factory, endpoint, lambda request: httpx.Response(500)
    )

    assert result.response_time_ms is not None


async def test_reports_timeout_with_the_configured_budget(client_factory, endpoint):
    def time_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    result = await check_against(client_factory, endpoint, time_out)

    assert result.status is HealthStatus.DOWN
    assert result.error == f"connection timeout after {TIMEOUT_SECONDS:g}s"
    assert result.response_time_ms is None, "no response arrived to measure"


async def test_reports_the_underlying_cause_of_a_connection_failure(
    client_factory, endpoint
):
    """httpx hides refused/DNS behind a generic message; we surface the cause."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            "All connection attempts failed", request=request
        ) from ConnectionRefusedError("[Errno 111] Connection refused")

    result = await check_against(client_factory, endpoint, refuse)

    assert result.status is HealthStatus.DOWN
    assert result.error == "connection failed: [Errno 111] Connection refused"


async def test_looks_inside_exception_groups_for_the_cause(client_factory, endpoint):
    """A host resolving to both IPv6 and IPv4 fails once per address.

    httpx reports that as a group whose own message ("2 sub-exceptions") is
    useless; the per-address error is what an operator needs.
    """

    def refuse_both_addresses(request: httpx.Request) -> httpx.Response:
        group = BaseExceptionGroup(
            "multiple connection attempts failed",
            [
                ConnectionRefusedError("[Errno 111] Connection refused"),
                ConnectionRefusedError("[Errno 111] Connection refused"),
            ],
        )
        raise httpx.ConnectError(
            "All connection attempts failed", request=request
        ) from group

    result = await check_against(client_factory, endpoint, refuse_both_addresses)

    assert result.error == "connection failed: [Errno 111] Connection refused"


async def test_survives_an_unexpected_exception(client_factory, endpoint):
    """The checker's contract is to report failures, never to raise them."""

    def explode(request: httpx.Request) -> httpx.Response:
        raise ValueError("something nobody predicted")

    result = await check_against(client_factory, endpoint, explode)

    assert result.status is HealthStatus.DOWN
    assert "something nobody predicted" in result.error
