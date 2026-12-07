"""
Centralized Exception Handlers Module.

Layer: HTTP Middleware / Error Formatting.
Interacts with: FastAPI application instance, `AppError` hierarchy,
    `RequestValidationError`, and `StarletteHTTPException`.

Responsibilities:
    - Translate all domain exceptions, Pydantic/FastAPI validation failures
      (including malformed JSON bodies), unknown routes (404), and unexpected
      server errors into a single consistent JSON structure:
      `{ "error": { "code": "...", "message": "...", ... } }`.

Does NOT own:
    - Business logic or deciding which validation rule failed (owned by services).
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.configs.constants import ErrorCode
from app.utils.exceptions import AppError

logger = logging.getLogger("airrigate.errors")


def _build_error_payload(
    code: str,
    message: str,
    details: Any | None = None,
) -> dict[str, Any]:
    """
    Construct the canonical error JSON envelope.

    Parameters:
        code (str): Machine-readable error code.
        message (str): Human-readable summary message.
        details (Any | None): Optional field-level diagnostic metadata.

    Returns:
        dict[str, Any]: Dictionary conforming to `ErrorResponse`.
    """
    error_body: dict[str, Any] = {
        "code": code,
        "message": message,
    }
    if details is not None:
        error_body["details"] = details
    return {"error": error_body}


def register_exception_handlers(app: FastAPI) -> None:
    """
    Attach centralized exception handlers to the FastAPI application.

    Why centralized handlers:
        Replaces per-controller try/except formatting blocks (such as those seen
        in the reference Express controllers) with a single uniform error
        translation layer across every endpoint.

    Parameters:
        app (FastAPI): Application instance being initialized.

    Returns:
        None
    """

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        """
        Handle predictable domain errors (`401`, `404`, `413`, `422`, `400`).

        Parameters:
            _request (Request): Active Starlette/FastAPI HTTP request.
            exc (AppError): Domain exception carrying `status_code`, `code`, and `message`.

        Returns:
            JSONResponse: Canonical error JSON payload with `exc.status_code`.
        """
        logger.warning(
            "Domain error raised",
            extra={
                "fields": {
                    "error_code": exc.code,
                    "status_code": exc.status_code,
                    "detail_message": exc.message,
                }
            },
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_build_error_payload(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        """
        Handle malformed JSON, missing envelopes, or invalid query/path types (HTTP 422).

        Parameters:
            _request (Request): Active Starlette/FastAPI HTTP request.
            exc (RequestValidationError): Pydantic/FastAPI validation exception.

        Returns:
            JSONResponse: HTTP 422 error payload listing sanitized validation issues.
        """
        sanitized_errors = [
            {
                "location": [str(part) for part in err.get("loc", ())],
                "message": err.get("msg", "Invalid value"),
                "type": err.get("type", "validation_error"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_build_error_payload(
                code=ErrorCode.VALIDATION_ERROR,
                message="Request validation failed",
                details=sanitized_errors,
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        """
        Handle framework HTTP errors such as unknown routes (404) or method errors (405).

        Parameters:
            _request (Request): Active Starlette/FastAPI HTTP request.
            exc (StarletteHTTPException): Framework-level HTTP exception.

        Returns:
            JSONResponse: Standardized JSON error response matching `ErrorResponse`.
        """
        if exc.status_code == 404:
            return JSONResponse(
                status_code=404,
                content=_build_error_payload(
                    code=ErrorCode.NOT_FOUND,
                    message="Requested resource or endpoint was not found",
                ),
            )
        return JSONResponse(
            status_code=exc.status_code,
            content=_build_error_payload(
                code=ErrorCode.BAD_REQUEST,
                message=str(exc.detail) if exc.detail else "HTTP request error",
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(
        _request: Request,
        exc: Exception,
    ) -> JSONResponse:
        """
        Catch-all handler preventing internal stack traces from leaking to clients.

        Parameters:
            _request (Request): Active Starlette/FastAPI HTTP request.
            exc (Exception): Unhandled server exception logged internally.

        Returns:
            JSONResponse: Safe HTTP 500 JSON error envelope.
        """
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content=_build_error_payload(
                code=ErrorCode.INTERNAL_ERROR,
                message="An unexpected internal server error occurred",
            ),
        )
