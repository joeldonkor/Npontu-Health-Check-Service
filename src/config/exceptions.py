"""Configuration-related exceptions."""


class InvalidConfigurationError(Exception):
    """Raised when the environment does not describe a usable monitor setup.

    Configuration errors are programmer/operator errors, not runtime faults, so
    they are surfaced loudly at startup rather than tolerated like a failing
    downstream service.
    """
