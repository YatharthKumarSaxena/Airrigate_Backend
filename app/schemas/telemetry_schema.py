"""
Telemetry Ingestion & Rejection Schema Module.

Layer: HTTP Schema Contracts.
Interacts with: `TelemetryController`, `FarmsController`, and `TelemetryIngestionService`.

Responsibilities:
    - Define a tolerant outer batch request envelope (`TelemetryBatchRequest`)
      so individual malformed readings do not fail the whole batch with HTTP 422.
    - Define structured ingestion summary and farm rejection response models.
"""

from typing import Any

from pydantic import BaseModel, Field

from app.schemas.response_schema import UtcDateTime


class TelemetryBatchRequest(BaseModel):
    """
    Tolerant outer envelope for `POST /telemetry`.

    Why `readings` is typed as `list[dict[str, Any]]`:
        If individual reading fields (such as `ts` or `value`) were validated by
        strict Pydantic models at request parsing time, a single malformed
        timestamp like `"2026-11-11 25:00"` would cause FastAPI to return 422
        and reject the entire batch. Keeping elements as raw dicts delegates
        per-reading validation to `TelemetryIngestionService` so valid items are
        stored and invalid items are recorded individually in `rejections`.
    """

    readings: list[dict[str, Any]] = Field(
        ...,
        description="Batch of up to 500 raw sensor reading payloads.",
    )


class RejectedReadingItem(BaseModel):
    """Per-reading rejection summary referencing the reading's original batch index."""

    index: int
    reason: str


class TelemetryBatchResponse(BaseModel):
    """Batch ingestion outcome summary returned by `POST /telemetry`."""

    accepted: int
    duplicates: int
    rejected: list[RejectedReadingItem]


class RejectionRecordResponse(BaseModel):
    """Single persisted rejection audit record returned by `GET /farms/{id}/rejections`."""

    id: int
    farm_id: int
    received_at: UtcDateTime
    reason: str
    raw_payload: dict[str, Any]


class FarmRejectionsResponse(BaseModel):
    """Response wrapper for farm rejection queries."""

    farm_id: int
    count: int
    items: list[RejectionRecordResponse]
