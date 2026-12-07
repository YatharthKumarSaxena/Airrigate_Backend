"""
Device Readings & Gaps Schema Module.

Layer: HTTP Schema Contracts.
Interacts with: `DevicesController`, `ReadingService`, and `GapService`.
"""

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.response_schema import UtcDateTime


class ReadingItemResponse(BaseModel):
    """Single stored telemetry reading serialized with UTC ISO 8601 timestamp."""

    id: int
    device_id: str
    seq: int
    ts: UtcDateTime
    value: float


class PaginatedReadingsResponse(BaseModel):
    """Cursor-paginated reading history returned by `GET /devices/{id}/readings`."""

    device_id: str
    items: list[ReadingItemResponse]
    next_cursor: str | None = None
    has_more: bool


class GapItemResponse(BaseModel):
    """
    Missing-data interval detected between two consecutive readings > 30 minutes apart.

    Uses `alias="from"` / `alias="to"` so Python attribute access avoids the
    reserved `from` keyword while JSON output matches the specification exactly.
    """

    model_config = ConfigDict(populate_by_name=True)

    from_ts: UtcDateTime = Field(alias="from", serialization_alias="from")
    to_ts: UtcDateTime = Field(alias="to", serialization_alias="to")
    missing_readings: int


class DeviceGapsResponse(BaseModel):
    """Response wrapper for `GET /devices/{id}/gaps`."""

    device_id: str
    gaps: list[GapItemResponse]
