"""
Telemetry Routes Module.

Layer: HTTP Routing.
Interacts with: `authenticate_gateway`, `ingest_telemetry_controller`,
    and `TelemetryBatchRequest` / `TelemetryBatchResponse`.
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.configs.database import get_db_session
from app.configs.settings import Settings, get_settings
from app.controllers.telemetry_controller import ingest_telemetry_controller
from app.middlewares.common.gateway_auth import authenticate_gateway
from app.models.farm_model import Farm
from app.schemas.response_schema import ErrorResponse
from app.schemas.telemetry_schema import TelemetryBatchRequest, TelemetryBatchResponse

router = APIRouter(tags=["Telemetry"])


@router.post(
    "/telemetry",
    response_model=TelemetryBatchResponse,
    status_code=status.HTTP_200_OK,
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid X-Gateway-Key"},
        413: {"model": ErrorResponse, "description": "Batch exceeds 500 readings"},
        422: {"model": ErrorResponse, "description": "Malformed request envelope"},
    },
    summary="Ingest a batch of sensor telemetry readings",
)
def post_telemetry(
    payload: TelemetryBatchRequest,
    farm: Farm = Depends(authenticate_gateway),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TelemetryBatchResponse:
    """
    Ingest up to 500 sensor readings from an authenticated farm gateway.

    Execution Flow:
        1. `authenticate_gateway`: Validates `X-Gateway-Key` (401 on failure).
        2. `get_db_session`: Opens a transactional SQLAlchemy session.
        3. `get_settings`: Injects batch size and timestamp skew limits.
        4. Delegates to `ingest_telemetry_controller` for 413 check & ingestion.

    Parameters:
        payload (TelemetryBatchRequest): Tolerant batch envelope holding raw reading dicts.
        farm (Farm): Authenticated `Farm` entity resolved from `X-Gateway-Key`.
        session (Session): Request-scoped SQLAlchemy session.
        settings (Settings): Typed runtime settings.

    Returns:
        TelemetryBatchResponse: Accepted count, duplicate count, and indexed rejections.
    """
    return ingest_telemetry_controller(
        payload=payload,
        farm=farm,
        session=session,
        settings=settings,
    )
