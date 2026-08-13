"""Structured (JSON lines) logging.

One JSON object per line is what log shippers and query tools expect, and it
keeps fields like the service name queryable instead of buried in prose. The
standard library is enough for this, so no logging dependency is added.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

#: Attributes every LogRecord carries. Anything else was passed by the caller
#: via `extra=` and belongs in the structured output.
_RESERVED_RECORD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__
) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    """Render log records as single-line JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _iso_timestamp(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **_context_fields(record),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        # default=str keeps a stray non-serialisable value from raising inside
        # the logging path, where the error would be hard to trace.
        return json.dumps(payload, default=str)


def _context_fields(record: logging.LogRecord) -> dict[str, Any]:
    return {
        key: value
        for key, value in record.__dict__.items()
        if key not in _RESERVED_RECORD_ATTRS
    }


def _iso_timestamp(created: float) -> str:
    return datetime.fromtimestamp(created, UTC).isoformat().replace("+00:00", "Z")
