"""
Farms Routes Module.

Layer: HTTP Routing.
Interacts with: `require_resource_exists`, `get_farm_rejections_controller`.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.configs.database import get_db_session
from app.controllers.farms_controller import get_farm_rejections_controller
from app.factories.validation_factory import require_resource_exists
from app.models.farm_model import Farm
from app.repositories.postgres.farm_repository import PostgresFarmRepository
from app.schemas.response_schema import ErrorResponse
from app.schemas.telemetry_schema import FarmRejectionsResponse

router = APIRouter(prefix="/farms", tags=["Farms"])

require_farm = require_resource_exists(
    resource_name="Farm",
    repo_factory=PostgresFarmRepository,
    loader_method="get_by_id",
    param_name="id",
    id_type=int,
)


@router.get(
    "/{id}/rejections",
    response_model=FarmRejectionsResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Farm not found"},
        422: {"model": ErrorResponse, "description": "Invalid reason filter"},
    },
    summary="List rejected telemetry payloads for a farm",
)
def get_farm_rejections(
    farm: Farm = Depends(require_farm),
    reason: str | None = Query(
        default=None,
        description="Optional filter: unknown_device, invalid_timestamp, future_timestamp, or out_of_range.",
    ),
    limit: int = Query(
        default=100,
        ge=1,
        le=500,
        description="Maximum rejection records to return (1-500).",
    ),
    session: Session = Depends(get_db_session),
) -> FarmRejectionsResponse:
    """
    Return rejected telemetry readings for a farm ordered newest-first.

    Parameters:
        farm (Farm): Verified `Farm` injected by `require_farm` (404 if missing).
        reason (str | None): Optional canonical rejection reason filter.
        limit (int): Maximum number of rejection records to return (`1..500`).
        session (Session): Request-scoped SQLAlchemy session.

    Returns:
        FarmRejectionsResponse: Matching rejection audit items with raw payloads.
    """
    return get_farm_rejections_controller(
        farm=farm,
        reason=reason,
        limit=limit,
        session=session,
    )
