"""
Central Route Registry Module.

Layer: HTTP Routing.
Interacts with: `FastAPI` application instance and domain route modules.

Responsibilities:
    - Mirror `Reference_Backend_Service/src/routes/index.js` by centralizing
      all router registrations and health-check probes in one predictable place.
"""

from fastapi import APIRouter, FastAPI

from app.configs.settings import get_settings
from app.routes.devices_routes import router as devices_router
from app.routes.farms_routes import router as farms_router
from app.routes.telemetry_routes import router as telemetry_router
from app.routes.zones_routes import router as zones_router
from app.schemas.response_schema import HealthResponse

health_router = APIRouter(tags=["Health"])


@health_router.get(
    "/health",
    response_model=HealthResponse,
    summary="Service liveness probe",
)
def health_check() -> HealthResponse:
    """Return service liveness status for Docker and load-balancer health checks."""
    settings = get_settings()
    return HealthResponse(status="ok", service=settings.app_name)


def register_routes(app: FastAPI) -> None:
    """
    Mount all API routers onto the FastAPI application.

    Parameters:
        app (FastAPI): Target FastAPI application instance.

    Returns:
        None
    """
    app.include_router(health_router)
    app.include_router(telemetry_router)
    app.include_router(devices_router)
    app.include_router(zones_router)
    app.include_router(farms_router)
