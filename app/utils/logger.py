"""
Structured JSON Logging Utility Module.

Layer: Utility / Observability.
Interacts with: `app.middlewares.common.request_context`, `app.main`, and
    all application modules emitting log records.

Responsibilities:
    - Maintain a request-scoped `ContextVar` holding the active `request_id`.
    - Format all Python `logging` records as single-line structured JSON objects
      containing timestamp, severity level, logger name, `request_id`, and message.

Does NOT own:
    - HTTP request/response lifecycle or header injection (owned by middleware).
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

# ContextVar isolates the active request's correlation ID across async tasks
# and concurrent worker threads without leaking between requests.
_request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)


def set_request_id(request_id: str | None) -> None:
    """
    Bind a correlation `request_id` to the current execution context.

    Parameters:
        request_id (str | None): UUID string assigned to the active HTTP request,
            or None outside request scope.

    Returns:
        None
    """
    _request_id_ctx.set(request_id)


def get_request_id() -> str | None:
    """
    Retrieve the active correlation `request_id` for the current context.

    Returns:
        str | None: Current request ID if inside an HTTP request, else None.
    """
    return _request_id_ctx.get()


class JsonLogFormatter(logging.Formatter):
    """
    Logging formatter that serializes every log record as a JSON object.

    Each log line automatically includes `timestamp` (UTC ISO 8601), `level`,
    `logger`, `request_id`, `message`, and any structured `extra` attributes.
    """

    def format(self, record: logging.LogRecord) -> str:
        """
        Convert a `LogRecord` into a single-line JSON string.

        Parameters:
            record (logging.LogRecord): Standard Python log record.

        Returns:
            str: JSON-encoded log payload.
        """
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": get_request_id() or "-",
            "message": record.getMessage(),
        }

        # Include optional structured metadata attached via `extra={"fields": {...}}`.
        extra_fields = getattr(record, "fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """
    Configure root application logging to emit structured JSON lines to stdout.

    Parameters:
        level (str): Logging threshold name (e.g., "INFO", "DEBUG").

    Returns:
        None

    Side Effects:
        Replaces existing handlers on the root logger so Uvicorn/FastAPI logs
        and application logs share consistent JSON formatting.
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)
