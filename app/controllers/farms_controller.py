"""
Farms Controller Module.

Layer: HTTP Controller.
Interacts with: `ReadingQueryService`, `RejectionReason`, and PostgreSQL repositories.

Responsibilities:
    - Validate optional `reason` query filter against canonical rejection reasons
      or pass through cleanly.
    - Delegate farm rejection lookup to `ReadingQueryService`.
"""

from sqlalchemy.orm import Session

from app.configs.constants import RejectionReason
from app.models.farm_model import Farm
from app.repositories.postgres.reading_repository import PostgresReadingRepository
from app.repositories.postgres.rejection_repository import PostgresRejectionRepository
from app.schemas.telemetry_schema import FarmRejectionsResponse
from app.services.analytics.reading_service import ReadingQueryService
from app.utils.exceptions import ValidationError


def get_farm_rejections_controller(
    farm: Farm,
    reason: str | None,
    limit: int,
    session: Session,
) -> FarmRejectionsResponse:
    """
    Handle `GET /farms/{id}/rejections` with optional rejection-reason filtering.

    Parameters:
        farm (Farm): Verified `Farm` entity injected by existence dependency.
        reason (str | None): Optional rejection reason filter.
        limit (int): Maximum number of rejection entries to return.
        session (Session): Request-scoped SQLAlchemy database session.

    Returns:
        FarmRejectionsResponse: Audit list of rejected payloads for the farm.

    Raises:
        ValidationError: HTTP 422 if `reason` is not one of the canonical
            `RejectionReason` values.
    """
    if reason is not None:
        valid_reasons = {item.value for item in RejectionReason}
        if reason not in valid_reasons:
            raise ValidationError(
                message=f"Invalid rejection reason '{reason}'",
                details={
                    "reason": f"Must be one of: {', '.join(sorted(valid_reasons))}"
                },
            )

    service = ReadingQueryService(
        reading_repo=PostgresReadingRepository(session),
        rejection_repo=PostgresRejectionRepository(session),
    )
    return service.get_farm_rejections(
        farm_id=farm.id,
        reason=reason,
        limit=limit,
    )
