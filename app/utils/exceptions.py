"""
Centralized Domain Exceptions Module.

Layer: Utility / Error Contract.
Interacts with: Middleware, Controllers, Services, and `exception_handlers.py`.

Responsibilities:
    - Define typed HTTP-aware domain exceptions so services and dependencies can
      signal error conditions (`401`, `404`, `413`, `422`, `400`) without
      constructing raw JSON responses directly.

Does NOT own:
    - Serialization of exceptions into HTTP JSON bodies (owned by centralized
      exception handlers in `app.middlewares.handlers.exception_handlers`).
"""

from typing import Any

from app.configs.constants import ErrorCode


class AppError(Exception):
    """
    Base class for all predictable domain and HTTP boundary errors.

    Attributes:
        status_code (int): HTTP status code to return to the client.
        code (str): Machine-readable error identifier from `ErrorCode`.
        message (str): Human-readable explanation safe for API consumers.
        details (Any | None): Optional structured field-level context.
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class UnauthorizedError(AppError):
    """Raised when `X-Gateway-Key` is missing or fails verification (HTTP 401)."""

    def __init__(self, message: str = "Invalid gateway credentials") -> None:
        super().__init__(status_code=401, code=ErrorCode.UNAUTHORIZED, message=message)


class NotFoundError(AppError):
    """Raised when a requested Farm, Zone, or Device does not exist (HTTP 404)."""

    def __init__(self, message: str = "Requested resource was not found") -> None:
        super().__init__(status_code=404, code=ErrorCode.NOT_FOUND, message=message)


class PayloadTooLargeError(AppError):
    """Raised when a telemetry batch exceeds 500 readings (HTTP 413)."""

    def __init__(
        self,
        message: str = "Telemetry batch exceeds the maximum limit of 500 readings",
    ) -> None:
        super().__init__(status_code=413, code=ErrorCode.PAYLOAD_TOO_LARGE, message=message)


class ValidationError(AppError):
    """Raised for invalid query parameters, cursors, or request shapes (HTTP 422)."""

    def __init__(
        self,
        message: str = "Request validation failed",
        details: Any | None = None,
    ) -> None:
        super().__init__(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            message=message,
            details=details,
        )


class BadRequestError(AppError):
    """Raised for semantically invalid requests (HTTP 400)."""

    def __init__(self, message: str = "Bad request", details: Any | None = None) -> None:
        super().__init__(
            status_code=400,
            code=ErrorCode.BAD_REQUEST,
            message=message,
            details=details,
        )
