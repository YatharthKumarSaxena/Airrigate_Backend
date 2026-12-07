"""
Shared Response & Error Schema Module.

Layer: HTTP Schema Contracts.
Interacts with: `exception_handlers.py`, `app.routes.index`, and all API schemas.

Responsibilities:
    - Provide the reusable `UtcDateTime` annotated type so every timestamp
      returned by the API is serialized in ISO 8601 UTC (`...Z`).
    - Define the standardized error response envelope (`ErrorResponse`).
"""

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, PlainSerializer

from app.utils.datetime_utils import format_utc_iso

# Annotated datetime type that enforces UTC ISO 8601 serialization (`Z` suffix)
# across every API response model without repeating field serializers.
UtcDateTime = Annotated[
    datetime,
    PlainSerializer(format_utc_iso, return_type=str, when_used="json"),
]


class ErrorDetail(BaseModel):
    """Structured error body returned inside `ErrorResponse`."""

    code: str
    message: str
    details: Any | None = None


class ErrorResponse(BaseModel):
    """Canonical top-level JSON error envelope for 4xx/5xx responses."""

    error: ErrorDetail


class HealthResponse(BaseModel):
    """Service health probe response."""

    status: str
    service: str
