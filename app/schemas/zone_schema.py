"""
Zone Analytics Schema Module.

Layer: HTTP Schema Contracts.
Interacts with: `ZonesController`, `DailyAnalyticsService`, and `IrrigationEventService`.
"""

from datetime import date

from pydantic import BaseModel

from app.schemas.response_schema import UtcDateTime


class DeviceCompletenessResponse(BaseModel):
    """Per-device daily data completeness metrics against the 96-reading expectation."""

    device_id: str
    received_readings: int
    expected_readings: int
    percentage: float


class DailyZoneSummaryResponse(BaseModel):
    """Aggregated farm-local calendar day metrics for an irrigation zone."""

    date: date
    water_litres: float
    avg_moisture: float | None
    min_moisture: float | None
    completeness: list[DeviceCompletenessResponse]


class ZoneDailyResponse(BaseModel):
    """Response wrapper for `GET /zones/{id}/daily`."""

    zone_id: int
    timezone: str
    days: list[DailyZoneSummaryResponse]


class IrrigationEventResponse(BaseModel):
    """Single detected continuous irrigation event."""

    start: UtcDateTime
    end: UtcDateTime
    readings: int
    total_litres: float


class ZoneIrrigationEventsResponse(BaseModel):
    """Response wrapper for `GET /zones/{id}/irrigation-events`."""

    zone_id: int
    timezone: str
    events: list[IrrigationEventResponse]
