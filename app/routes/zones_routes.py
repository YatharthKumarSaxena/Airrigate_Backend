"""
Zones Routes Module.

Layer: HTTP Routing.
Interacts with: `require_resource_exists`, `get_zone_daily_controller`,
    and `get_zone_irrigation_events_controller`.
"""

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.configs.database import get_db_session
from app.configs.settings import Settings, get_settings
from app.controllers.zones_controller import (
    get_zone_daily_controller,
    get_zone_irrigation_events_controller,
)
from app.factories.validation_factory import require_resource_exists
from app.models.zone_model import Zone
from app.repositories.postgres.zone_repository import PostgresZoneRepository
from app.schemas.response_schema import ErrorResponse
from app.schemas.zone_schema import ZoneDailyResponse, ZoneIrrigationEventsResponse

router = APIRouter(prefix="/zones", tags=["Zones"])

# Eagerly load parent Farm so daily/event analytics know the farm's IANA timezone.
require_zone_with_farm = require_resource_exists(
    resource_name="Zone",
    repo_factory=PostgresZoneRepository,
    loader_method="get_with_farm",
    param_name="id",
    id_type=int,
)


@router.get(
    "/{id}/daily",
    response_model=ZoneDailyResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Zone not found"},
        422: {"model": ErrorResponse, "description": "Invalid date filter"},
    },
    summary="Compute daily water, moisture, and completeness rollup in farm local time",
)
def get_zone_daily(
    zone: Zone = Depends(require_zone_with_farm),
    from_date: date | None = Query(
        default=None,
        alias="from",
        description="Inclusive start date in the farm's local timezone (YYYY-MM-DD).",
    ),
    to_date: date | None = Query(
        default=None,
        alias="to",
        description="Inclusive end date in the farm's local timezone (YYYY-MM-DD).",
    ),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ZoneDailyResponse:
    """
    Return daily water usage, moisture averages/minimums, and per-device
    completeness percentages grouped by the farm's local calendar date.

    Parameters:
        zone (Zone): Verified `Zone` with `zone.farm` loaded by `require_zone_with_farm`.
        from_date (date | None): Inclusive farm-local start date (`YYYY-MM-DD`).
        to_date (date | None): Inclusive farm-local end date (`YYYY-MM-DD`).
        session (Session): Request-scoped SQLAlchemy session.
        settings (Settings): Typed runtime settings (`expected_daily_readings_per_device`).

    Returns:
        ZoneDailyResponse: Daily rollups sorted ascending by farm-local date.
    """
    return get_zone_daily_controller(
        zone=zone,
        from_date=from_date,
        to_date=to_date,
        session=session,
        settings=settings,
    )


@router.get(
    "/{id}/irrigation-events",
    response_model=ZoneIrrigationEventsResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Zone not found"},
        422: {"model": ErrorResponse, "description": "Invalid date filter"},
    },
    summary="Identify continuous irrigation events for a zone",
)
def get_zone_irrigation_events(
    zone: Zone = Depends(require_zone_with_farm),
    from_date: date | None = Query(
        default=None,
        alias="from",
        description="Inclusive start date (farm-local date of event start, YYYY-MM-DD).",
    ),
    to_date: date | None = Query(
        default=None,
        alias="to",
        description="Inclusive end date (farm-local date of event start, YYYY-MM-DD).",
    ),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ZoneIrrigationEventsResponse:
    """
    Segment consecutive positive flow readings into discrete irrigation events.

    Parameters:
        zone (Zone): Verified `Zone` with `zone.farm` loaded by `require_zone_with_farm`.
        from_date (date | None): Inclusive farm-local start date filter (`event.start`).
        to_date (date | None): Inclusive farm-local end date filter (`event.start`).
        session (Session): Request-scoped SQLAlchemy session.
        settings (Settings): Typed runtime settings (`event_max_interval_minutes`).

    Returns:
        ZoneIrrigationEventsResponse: Chronological list of detected irrigation events.
    """
    return get_zone_irrigation_events_controller(
        zone=zone,
        from_date=from_date,
        to_date=to_date,
        session=session,
        settings=settings,
    )
