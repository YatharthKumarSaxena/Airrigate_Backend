"""
Devices Routes Module.

Layer: HTTP Routing.
Interacts with: `require_resource_exists`, `get_device_readings_controller`,
    and `get_device_gaps_controller`.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.configs.database import get_db_session
from app.configs.settings import Settings, get_settings
from app.controllers.devices_controller import (
    get_device_gaps_controller,
    get_device_readings_controller,
)
from app.factories.validation_factory import require_resource_exists
from app.models.device_model import Device
from app.repositories.postgres.device_repository import PostgresDeviceRepository
from app.schemas.device_schema import DeviceGapsResponse, PaginatedReadingsResponse
from app.schemas.response_schema import ErrorResponse

router = APIRouter(prefix="/devices", tags=["Devices"])

# Reusable 404 existence dependency created via factory pattern.
require_device = require_resource_exists(
    resource_name="Device",
    repo_factory=PostgresDeviceRepository,
    loader_method="get_by_id",
    param_name="id",
)


@router.get(
    "/{id}/readings",
    response_model=PaginatedReadingsResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Device not found"},
        422: {"model": ErrorResponse, "description": "Invalid filter or cursor"},
    },
    summary="List device readings sorted by timestamp with cursor pagination",
)
def get_device_readings(
    device: Device = Depends(require_device),
    from_raw: str | None = Query(
        default=None,
        alias="from",
        description="Inclusive ISO 8601 start timestamp with timezone (UTC recommended).",
    ),
    to_raw: str | None = Query(
        default=None,
        alias="to",
        description="Inclusive ISO 8601 end timestamp with timezone (UTC recommended).",
    ),
    cursor: str | None = Query(
        default=None,
        description="Opaque Base64 cursor returned by the previous page.",
    ),
    limit: int = Query(
        default=100,
        ge=1,
        le=500,
        description="Maximum number of readings per page (1-500).",
    ),
    session: Session = Depends(get_db_session),
) -> PaginatedReadingsResponse:
    """
    Retrieve chronologically ordered telemetry readings for a single device.

    Parameters:
        device (Device): Verified `Device` injected by `require_device` (404 if missing).
        from_raw (str | None): Optional inclusive ISO 8601 start timestamp with timezone.
        to_raw (str | None): Optional inclusive ISO 8601 end timestamp with timezone.
        cursor (str | None): Optional opaque Base64 pagination token (`(ts, id)`).
        limit (int): Maximum items returned per page (`1..500`).
        session (Session): Request-scoped SQLAlchemy session.

    Returns:
        PaginatedReadingsResponse: Page of readings, `next_cursor`, and `has_more`.
    """
    return get_device_readings_controller(
        device=device,
        from_raw=from_raw,
        to_raw=to_raw,
        cursor=cursor,
        limit=limit,
        session=session,
    )


@router.get(
    "/{id}/gaps",
    response_model=DeviceGapsResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Device not found"},
        422: {"model": ErrorResponse, "description": "Invalid timestamp filter"},
    },
    summary="Detect missing-data periods (> 30 minutes) for a device",
)
def get_device_gaps(
    device: Device = Depends(require_device),
    from_raw: str | None = Query(
        default=None,
        alias="from",
        description="Optional inclusive ISO 8601 start timestamp with timezone.",
    ),
    to_raw: str | None = Query(
        default=None,
        alias="to",
        description="Optional inclusive ISO 8601 end timestamp with timezone.",
    ),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> DeviceGapsResponse:
    """
    Identify consecutive reading intervals exceeding 30 minutes and compute
    missing 15-minute slots.

    Parameters:
        device (Device): Verified `Device` injected by `require_device`.
        from_raw (str | None): Optional inclusive ISO 8601 start timestamp with timezone.
        to_raw (str | None): Optional inclusive ISO 8601 end timestamp with timezone.
        session (Session): Request-scoped SQLAlchemy session.
        settings (Settings): Typed runtime settings providing `gap_threshold_minutes`.

    Returns:
        DeviceGapsResponse: Detected gap intervals (`from`, `to`, `missing_readings`).
    """
    return get_device_gaps_controller(
        device=device,
        from_raw=from_raw,
        to_raw=to_raw,
        session=session,
        settings=settings,
    )
