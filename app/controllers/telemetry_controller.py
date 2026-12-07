"""
Telemetry Controller Module.

Layer: HTTP Controller.
Interacts with: `TelemetryIngestionService`, `enforce_max_batch_size`,
    and PostgreSQL repositories.

Responsibilities:
    - Enforce the 500-reading batch ceiling (`413 Payload Too Large`).
    - Construct `TelemetryIngestionService` with request-scoped repositories.
    - Delegate batch processing and return `TelemetryBatchResponse`.

Does NOT own:
    - Gateway credential verification (handled by `authenticate_gateway` dependency).
    - Per-reading validation rules or database conflict logic (handled by service/repo).
"""

from sqlalchemy.orm import Session

from app.configs.settings import Settings
from app.factories.validation_factory import enforce_max_batch_size
from app.models.farm_model import Farm
from app.repositories.postgres.device_repository import PostgresDeviceRepository
from app.repositories.postgres.reading_repository import PostgresReadingRepository
from app.repositories.postgres.rejection_repository import PostgresRejectionRepository
from app.schemas.telemetry_schema import TelemetryBatchRequest, TelemetryBatchResponse
from app.services.ingestion.telemetry_ingestion_service import TelemetryIngestionService


def ingest_telemetry_controller(
    payload: TelemetryBatchRequest,
    farm: Farm,
    session: Session,
    settings: Settings,
) -> TelemetryBatchResponse:
    """
    Handle `POST /telemetry` batch ingestion for an authenticated farm gateway.

    Parameters:
        payload (TelemetryBatchRequest): Parsed tolerant batch envelope.
        farm (Farm): Authenticated farm resolved from `X-Gateway-Key`.
        session (Session): Request-scoped SQLAlchemy database session.
        settings (Settings): Typed runtime settings containing batch size limits.

    Returns:
        TelemetryBatchResponse: Counts of accepted, duplicate, and rejected items.

    Raises:
        PayloadTooLargeError: HTTP 413 if `len(payload.readings) > 500`.
    """
    enforce_max_batch_size(
        items=payload.readings,
        max_size=settings.max_telemetry_batch_size,
    )

    service = TelemetryIngestionService(
        session=session,
        device_repo=PostgresDeviceRepository(session),
        reading_repo=PostgresReadingRepository(session),
        rejection_repo=PostgresRejectionRepository(session),
        settings=settings,
    )
    return service.ingest_batch(farm=farm, raw_readings=payload.readings)
