"""
Zones Controller Module.

Layer: HTTP Controller.
Interacts with: `DailyAnalyticsService`, `IrrigationEventService`,
    `validation_factory`, and PostgreSQL repositories.

Responsibilities:
    - Validate local date-range bounds (`from <= to`).
    - Delegate daily rollup and irrigation-event segmentation to analytics services.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.configs.settings import Settings
from app.factories.validation_factory import validate_chronological_bounds
from app.models.zone_model import Zone
from app.repositories.postgres.device_repository import PostgresDeviceRepository
from app.repositories.postgres.reading_repository import PostgresReadingRepository
from app.schemas.zone_schema import ZoneDailyResponse, ZoneIrrigationEventsResponse
from app.services.analytics.daily_analytics_service import DailyAnalyticsService
from app.services.analytics.irrigation_event_service import IrrigationEventService


def get_zone_daily_controller(
    zone: Zone,
    from_date: date | None,
    to_date: date | None,
    session: Session,
    settings: Settings,
) -> ZoneDailyResponse:
    """
    Handle `GET /zones/{id}/daily` for farm-local daily water/moisture summaries.

    Parameters:
        zone (Zone): Verified `Zone` entity (with `zone.farm` loaded).
        from_date (date | None): Optional inclusive farm-local start date.
        to_date (date | None): Optional inclusive farm-local end date.
        session (Session): Request-scoped SQLAlchemy database session.
        settings (Settings): Typed runtime configuration.

    Returns:
        ZoneDailyResponse: Daily summaries in farm-local calendar dates.
    """
    validate_chronological_bounds(from_date, to_date, field_prefix="daily")

    service = DailyAnalyticsService(
        device_repo=PostgresDeviceRepository(session),
        reading_repo=PostgresReadingRepository(session),
        settings=settings,
    )
    return service.get_zone_daily_summary(
        zone=zone,
        from_date=from_date,
        to_date=to_date,
    )


def get_zone_irrigation_events_controller(
    zone: Zone,
    from_date: date | None,
    to_date: date | None,
    session: Session,
    settings: Settings,
) -> ZoneIrrigationEventsResponse:
    """
    Handle `GET /zones/{id}/irrigation-events` for flow-event segmentation.

    Parameters:
        zone (Zone): Verified `Zone` entity (with `zone.farm` loaded).
        from_date (date | None): Optional inclusive local start-date filter.
        to_date (date | None): Optional inclusive local end-date filter.
        session (Session): Request-scoped SQLAlchemy database session.
        settings (Settings): Typed runtime configuration.

    Returns:
        ZoneIrrigationEventsResponse: Detected irrigation events sorted chronologically.
    """
    validate_chronological_bounds(from_date, to_date, field_prefix="irrigation_events")

    service = IrrigationEventService(
        reading_repo=PostgresReadingRepository(session),
        settings=settings,
    )
    return service.get_zone_irrigation_events(
        zone=zone,
        from_date=from_date,
        to_date=to_date,
    )
