"""Helpers for reading typed values out of an environment mapping.

Every helper takes the mapping explicitly instead of reaching for `os.environ`,
so configuration parsing can be unit tested without mutating global state.
"""

from collections.abc import Mapping

from src.config.exceptions import InvalidConfigurationError


def read_positive_float(env: Mapping[str, str], key: str, default: float) -> float:
    """Return `key` as a float greater than zero, or `default` when unset."""
    raw = env.get(key, "").strip()
    if not raw:
        return default

    try:
        value = float(raw)
    except ValueError as exc:
        raise InvalidConfigurationError(
            f"{key} must be a number, got {raw!r}."
        ) from exc

    if value <= 0:
        raise InvalidConfigurationError(f"{key} must be greater than 0, got {value}.")
    return value
