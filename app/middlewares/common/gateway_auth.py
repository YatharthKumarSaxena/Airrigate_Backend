"""
Gateway Authentication Dependency Module.

Layer: HTTP Middleware / Authentication Dependency.
Interacts with: `app.configs.constants`, `app.configs.settings`,
    `app.utils.security`, `PostgresFarmRepository`, and `UnauthorizedError`.

Responsibilities:
    - Extract the `X-Gateway-Key` header from `POST /telemetry` requests.
    - Hash the incoming key with the server pepper (`HMAC-SHA256`) and resolve
      the owning `Farm` via `PostgresFarmRepository`.
    - Reject missing, blank, or unrecognized credentials with HTTP 401.

Does NOT own:
    - Per-reading device authorization (handled by `TelemetryIngestionService`
      Rule 1 so cross-farm device attempts are logged as `unknown_device`).
"""

import logging

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.configs.constants import GATEWAY_KEY_HEADER
from app.configs.database import get_db_session
from app.configs.settings import Settings, get_settings
from app.models.farm_model import Farm
from app.repositories.postgres.farm_repository import PostgresFarmRepository
from app.utils.exceptions import UnauthorizedError
from app.utils.security import hash_gateway_key

logger = logging.getLogger("airrigate.auth")


def authenticate_gateway(
    x_gateway_key: str | None = Header(default=None, alias=GATEWAY_KEY_HEADER),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> Farm:
    """
    FastAPI dependency authenticating a farm gateway via `X-Gateway-Key`.

    Why this runs as a FastAPI dependency rather than global middleware:
        Only `POST /telemetry` uses gateway-key authentication; read/analytics
        endpoints are queried by farm/zone/device IDs without a gateway header.
        Using `Depends(authenticate_gateway)` scopes auth cleanly and documents
        the header requirement in OpenAPI `/docs`.

    Parameters:
        x_gateway_key (str | None): Raw gateway secret from `X-Gateway-Key` header.
        session (Session): Request-scoped SQLAlchemy database session.
        settings (Settings): Typed application configuration containing `gateway_key_pepper`.

    Returns:
        Farm: Authenticated `Farm` ORM entity associated with the gateway key.

    Raises:
        UnauthorizedError: HTTP 401 if header is missing, blank, or invalid.
    """
    if x_gateway_key is None or not x_gateway_key.strip():
        logger.warning("Missing X-Gateway-Key header")
        raise UnauthorizedError("Invalid gateway credentials")

    key_hash = hash_gateway_key(
        raw_key=x_gateway_key,
        pepper=settings.gateway_key_pepper,
    )
    farm_repo = PostgresFarmRepository(session)
    farm = farm_repo.get_by_gateway_key_hash(key_hash)

    if farm is None:
        logger.warning("Invalid X-Gateway-Key rejected")
        raise UnauthorizedError("Invalid gateway credentials")

    return farm
