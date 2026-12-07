"""
Duplicate Query Parameter Guard Middleware Module.

Layer: HTTP Middleware / Request Guard.
Interacts with: FastAPI/Starlette request pipeline and `ErrorResponse`.

Responsibilities:
    - Replicate the reference service's `duplicateQueryParameterHandler`: reject
      ambiguous repeated query parameters (e.g., `?from=2026-11-10&from=2026-11-11`)
      with a standardized 422 JSON error envelope before route handlers execute.
"""

from collections import Counter
import logging

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.configs.constants import ErrorCode

logger = logging.getLogger("airrigate.middleware")


class DuplicateQueryParameterMiddleware(BaseHTTPMiddleware):
    """
    Rejects HTTP requests containing duplicate query parameter keys.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        """
        Inspect query keys before routing and abort if any key is repeated.

        Why this matters:
            FastAPI/Starlette silently picks the last occurrence when a single
            scalar query parameter is supplied twice (`?reason=a&reason=b`).
            Rejecting duplicates explicitly prevents subtle filter bugs.

        Parameters:
            request (Request): Incoming HTTP request.
            call_next (RequestResponseEndpoint): Next middleware or route handler.

        Returns:
            Response: Either 422 JSON error response or downstream handler response.
        """
        key_counts = Counter(key for key, _ in request.query_params.multi_items())
        duplicates = [key for key, count in key_counts.items() if count > 1]

        if duplicates:
            logger.warning(
                "Rejected request with duplicate query parameters",
                extra={"fields": {"duplicates": duplicates, "path": request.url.path}},
            )
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": ErrorCode.VALIDATION_ERROR,
                        "message": f"Duplicate query parameter(s) not allowed: {', '.join(duplicates)}",
                    }
                },
            )

        return await call_next(request)
