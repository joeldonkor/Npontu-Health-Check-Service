"""Domain model describing a monitored service."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ServiceEndpoint:
    """A single HTTP endpoint the monitor is responsible for probing.

    Immutable on purpose: configuration is read once at startup and shared
    across the monitoring thread and the request threads.
    """

    name: str
    url: str
