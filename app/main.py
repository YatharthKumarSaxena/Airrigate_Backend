"""
Application Entrypoint Module.

Layer: Application Bootstrap & ASGI Assembly.
Interacts with: `app.bootstrap`, `app.configs`, `app.middlewares`,
    `app.routes.index`, and Uvicorn ASGI server.

Responsibilities:
    - Execute the disciplined initialization sequence:
        1. Load `.env` and apply safe defaults (`apply_env_defaults`).
        2. Validate required environment configuration (`validate_environment`).
        3. Configure structured JSON logging (`configure_logging`).
        4. Construct the FastAPI app with lifespan DB connectivity verification.
        5. Register middleware in deterministic outer-to-inner order.
        6. Register centralized exception handlers and domain routers.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.bootstrap.env_defaults import apply_env_defaults
from app.bootstrap.env_validator import validate_environment
from app.configs.database import get_engine, verify_database_connection
from app.configs.settings import get_settings
from app.middlewares.common.request_context import RequestContextMiddleware
from app.middlewares.handlers.duplicate_query_middleware import DuplicateQueryParameterMiddleware
from app.middlewares.handlers.exception_handlers import register_exception_handlers
from app.routes.index import register_routes
from app.utils.logger import configure_logging

logger = logging.getLogger("airrigate.bootstrap")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """
    Manage FastAPI startup and shutdown lifecycle hooks.

    Why this exists:
        Mirrors the reference server's fail-fast boot contract by probing
        PostgreSQL before Uvicorn accepts HTTP requests and releasing pooled
        connections gracefully on shutdown.

    Parameters:
        _app (FastAPI): ASGI application instance supplied by FastAPI lifespan protocol.

    Yields:
        None: Control returns to FastAPI while the application serves requests.

    Raises:
        SQLAlchemyError: Propagates immediately if PostgreSQL is unreachable at startup.
    """
    logger.info("Verifying PostgreSQL database connectivity")
    verify_database_connection()
    logger.info("Airrigate Field Telemetry API started successfully")
    try:
        yield
    finally:
        # Close all pooled database connections cleanly on container/process stop.
        get_engine().dispose()
        logger.info("Database connection pool disposed")


def create_application() -> FastAPI:
    """
    Assemble and configure the FastAPI application following the boot pipeline.

    Returns:
        FastAPI: Fully configured ASGI application ready for Uvicorn or TestClient.
    """
    # Step 1 & 2: Load environment defaults and fail fast on invalid config.
    apply_env_defaults()
    validate_environment()

    # Step 3: Load typed Settings and initialize structured JSON logging.
    settings = get_settings()
    configure_logging(settings.log_level)

    # Step 4: Create FastAPI instance with OpenAPI metadata and lifespan hook.
    application = FastAPI(
        title="Airrigate – Field Telemetry API",
        description=(
            "Backend telemetry ingestion, validation, and agricultural time-series "
            "analytics API for farm irrigation gateways."
        ),
        version="1.0.0",
        lifespan=lifespan,
    )

    # Step 5: Register middleware.
    # Starlette executes middlewares in reverse registration order (last added =
    # outermost). Desired execution order on incoming requests:
    #   1. RequestContextMiddleware (request_id + structured access log)
    #   2. CORSMiddleware (preflight + origin headers)
    #   3. DuplicateQueryParameterMiddleware (reject repeated scalar query params)
    application.add_middleware(DuplicateQueryParameterMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Gateway-Key", "X-Request-ID"],
    )
    application.add_middleware(RequestContextMiddleware)

    # Step 6: Register centralized exception handlers and API routes.
    register_exception_handlers(application)
    register_routes(application)

    return application


app = create_application()
