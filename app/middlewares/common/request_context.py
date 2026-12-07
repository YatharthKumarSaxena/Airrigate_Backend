"""
Request Context & Structured Access Logging Middleware Module.

Layer: HTTP Middleware (Outermost Pipeline Layer).
Interacts with: `app.utils.logger`, `app.configs.constants`, and FastAPI/Starlette.

Responsibilities:
    - Inspect incoming `X-Request-ID` header (or generate a UUIDv4 if absent).
    - Bind the request ID to `app.utils.logger`'s `ContextVar` for the full
      request lifecycle so every log line emitted by controllers, services, and
      repositories carries `request_id`.
    - Emit a structured JSON completion log with HTTP method, path, status code,
      and latency in milliseconds.
    - Propagate `X-Request-ID` back to the caller in response headers.
"""

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.configs.constants import REQUEST_ID_HEADER
from app.utils.logger import set_request_id

logger = logging.getLogger("airrigate.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """
    ASGI/HTTP middleware managing per-request correlation IDs and access logs.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        """
        Wrap request execution with correlation ID binding and timing telemetry.

        Parameters:
            request (Request): Incoming Starlette/FastAPI HTTP request.
            call_next (RequestResponseEndpoint): Next middleware or route handler.

        Returns:
            Response: Outgoing HTTP response annotated with `X-Request-ID`.
        """
        incoming_id = request.headers.get(REQUEST_ID_HEADER, "").strip()
        # Reuse client-provided UUID when valid; otherwise generate a fresh UUIDv4.
        try:
            request_id = str(uuid.UUID(incoming_id)) if incoming_id else str(uuid.uuid4())
        except ValueError:
            request_id = str(uuid.uuid4())

        set_request_id(request_id)
        request.state.request_id = request_id
        start_time = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.exception(
                "Unhandled exception during HTTP request",
                extra={
                    "fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": duration_ms,
                    }
                },
            )
            set_request_id(None)
            raise

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        logger.info(
            "HTTP request completed",
            extra={
                "fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                }
            },
        )
        # Clear ContextVar so background/pooled tasks never inherit a stale ID.
        set_request_id(None)
        return response
