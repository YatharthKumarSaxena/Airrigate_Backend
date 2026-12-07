"""
Devices Controller Module.

Layer: HTTP Controller.
Interacts with: `ReadingQueryService`, `GapDetectionService`, `validation_factory`,
    and `PostgresReadingRepository` / `PostgresRejectionRepository`.

Responsibilities:
    - Validate optional UTC query timestamps (`from`, `to`) and chronological order.
    - Delegate paginated reading retrieval and gap analysis to domain services.
"""

from sqlalchemy.orm import Session

from app.configs.settings import Settings
from app.factories.validation_factory import (
    parse_optional_query_utc,
    validate_chronological_bounds,
)
from app.models.device_model import Device
from app.repositories.postgres.reading_repository import PostgresReadingRepository
from app.repositories.postgres.rejection_repository import PostgresRejectionRepository
from app.schemas.device_schema import DeviceGapsResponse, PaginatedReadingsResponse
from app.services.analytics.gap_service import GapDetectionService
from app.services.analytics.reading_service import ReadingQueryService


def get_device_readings_controller(
    device: Device,
    from_raw: str | None,
    to_raw: str | None,
    cursor: str | None,
    limit: int,
    session: Session,
) -> PaginatedReadingsResponse:
    """
    Handle `GET /devices/{id}/readings` with UTC filters and keyset pagination.

    Parameters:
        device (Device): Verified `Device` entity injected by existence dependency.
        from_raw (str | None): Optional ISO 8601 `from` query string.
        to_raw (str | None): Optional ISO 8601 `to` query string.
        cursor (str | None): Optional opaque pagination cursor token.
        limit (int): Maximum items to return per page.
        session (Session): Request-scoped SQLAlchemy database session.

    Returns:
        PaginatedReadingsResponse: Sorted readings page and optional `next_cursor`.
    """
    from_ts = parse_optional_query_utc(from_raw, "from")
    to_ts = parse_optional_query_utc(to_raw, "to")
    validate_chronological_bounds(from_ts, to_ts, field_prefix="readings")

    service = ReadingQueryService(
        reading_repo=PostgresReadingRepository(session),
        rejection_repo=PostgresRejectionRepository(session),
    )
    return service.get_device_readings(
        device_id=device.id,
        from_ts=from_ts,
        to_ts=to_ts,
        cursor=cursor,
        limit=limit,
    )


def get_device_gaps_controller(
    device: Device,
    from_raw: str | None,
    to_raw: str | None,
    session: Session,
    settings: Settings,
) -> DeviceGapsResponse:
    """
    Handle `GET /devices/{id}/gaps` for missing-data interval detection.

    Parameters:
        device (Device): Verified `Device` entity injected by existence dependency.
        from_raw (str | None): Optional ISO 8601 `from` query string.
        to_raw (str | None): Optional ISO 8601 `to` query string.
        session (Session): Request-scoped SQLAlchemy database session.
        settings (Settings): Typed runtime configuration.

    Returns:
        DeviceGapsResponse: Detected gaps exceeding 30 minutes.
    """
    from_ts = parse_optional_query_utc(from_raw, "from")
    to_ts = parse_optional_query_utc(to_raw, "to")
    validate_chronological_bounds(from_ts, to_ts, field_prefix="gaps")

    service = GapDetectionService(
        reading_repo=PostgresReadingRepository(session),
        settings=settings,
    )
    return service.get_device_gaps(
        device_id=device.id,
        from_ts=from_ts,
        to_ts=to_ts,
    )
