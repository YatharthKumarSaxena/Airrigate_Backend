"""
Reusable Validation & Dependency Factory Module.

Layer: Validation / Middleware Factory.
Interacts with: FastAPI Routes, Repositories, and Domain Exceptions.

Responsibilities:
    - Provide generic factory helpers that construct FastAPI dependencies and
      reusable validators for:
        1. Entity existence verification (`require_resource_exists`).
        2. Batch payload ceiling enforcement (`enforce_max_batch_size`).
        3. Timezone-aware query timestamp and date-range validation.

Why this exists:
    Mirrors the reference service's `middlewares/factory/` architecture in an
    idiomatic FastAPI style—eliminating duplicated 404 checks, batch size guards,
    and timestamp parsing across controllers.
"""

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.configs.database import get_db_session
from app.utils.datetime_utils import parse_aware_iso8601_to_utc
from app.utils.exceptions import NotFoundError, PayloadTooLargeError, ValidationError


def require_resource_exists(
    resource_name: str,
    repo_factory: Callable[[Session], Any],
    loader_method: str,
    param_name: str,
    id_type: type[int] | type[str] = str,
) -> Callable[..., Any]:
    """
    Factory that builds a FastAPI dependency verifying a path resource exists.

    Why this factory exists:
        Device, Zone, and Farm GET endpoints all share the same "fetch by ID or
        return HTTP 404" contract. Parameterizing the repository, loader method,
        and `id_type` ensures FastAPI parses numeric IDs (`int`) for Farms/Zones
        and string IDs (`str`) for Devices so PostgreSQL receives strictly typed
        SQL bind parameters.

    Parameters:
        resource_name (str): Human-readable entity name for 404 messages
            (e.g., `"Device"`, `"Zone"`, `"Farm"`).
        repo_factory (Callable[[Session], Any]): Concrete repository class/factory
            accepting a SQLAlchemy `Session`.
        loader_method (str): Method name on the repository that accepts the resource ID.
        param_name (str): Path parameter name in the FastAPI route (e.g., `"id"`).
        id_type (type[int] | type[str]): Expected Python/OpenAPI type for `{id}`.

    Returns:
        Callable[..., Any]: FastAPI dependency returning the loaded ORM entity.

    Raises:
        NotFoundError: HTTP 404 when the repository returns `None`.
    """

    def _dependency(
        id: Any,  # noqa: A002 - matches FastAPI `{id}` path parameter name across routes.
        session: Session = Depends(get_db_session),
    ) -> Any:
        """
        Resolve and verify the requested entity from PostgreSQL via FastAPI DI.

        Parameters:
            id (int | str): Path resource identifier (`{id}`) parsed by FastAPI
                according to `id_type`.
            session (Session): Request-scoped SQLAlchemy database session.

        Returns:
            Any: Loaded ORM entity instance (`Farm`, `Zone`, or `Device`).

        Raises:
            NotFoundError: HTTP 404 when the entity does not exist in PostgreSQL.
        """
        repo = repo_factory(session)
        loader = getattr(repo, loader_method)
        entity = loader(id)
        if entity is None:
            raise NotFoundError(f"{resource_name} '{id}' was not found")
        return entity

    # Apply the target path type annotation so FastAPI/Pydantic validates and
    # coerces `{id}` to `int` (for Farms/Zones) or `str` (for Devices).
    _dependency.__annotations__["id"] = id_type
    _dependency.__name__ = f"require_{resource_name.lower()}_exists"
    return _dependency


def enforce_max_batch_size(items: list[Any], max_size: int) -> None:
    """
    Enforce the upper bound on items in a single telemetry ingestion request.

    Why this is separate from Pydantic schema `max_length`:
        Pydantic's `max_length` raises `RequestValidationError` (HTTP 422),
        whereas the Airrigate specification explicitly mandates HTTP 413
        (`PayloadTooLargeError`) when a batch exceeds 500 readings.

    Parameters:
        items (list[Any]): Raw readings list from the request envelope.
        max_size (int): Maximum allowed batch size (default 500 from `Settings`).

    Returns:
        None

    Raises:
        PayloadTooLargeError: If `len(items) > max_size` (HTTP 413).
    """
    if len(items) > max_size:
        raise PayloadTooLargeError(
            f"Batch size {len(items)} exceeds maximum allowed limit of {max_size} readings"
        )


def parse_optional_query_utc(raw_value: str | None, field_name: str) -> datetime | None:
    """
    Validate and normalize an optional ISO 8601 query timestamp parameter to UTC.

    Parameters:
        raw_value (str | None): Raw query string value (e.g., `?from=...`).
        field_name (str): Query parameter name for structured 422 error details.

    Returns:
        datetime | None: UTC-aware `datetime` if provided, else None.

    Raises:
        ValidationError: If the timestamp is malformed or lacks timezone info.
    """
    if raw_value is None:
        return None
    try:
        return parse_aware_iso8601_to_utc(raw_value)
    except ValueError as exc:
        raise ValidationError(
            message=f"Invalid '{field_name}' timestamp parameter",
            details={field_name: str(exc)},
        ) from exc


def validate_chronological_bounds(
    from_bound: datetime | date | None,
    to_bound: datetime | date | None,
    field_prefix: str = "range",
) -> None:
    """
    Ensure `from <= to` whenever both filter boundaries are provided.

    Parameters:
        from_bound (datetime | date | None): Lower inclusive boundary.
        to_bound (datetime | date | None): Upper inclusive boundary.
        field_prefix (str): Context label for structured error details.

    Returns:
        None

    Raises:
        ValidationError: If `from_bound > to_bound` (HTTP 422).
    """
    if from_bound is not None and to_bound is not None and from_bound > to_bound:
        raise ValidationError(
            message="'from' boundary must not be later than 'to' boundary",
            details={field_prefix: "'from' must be <= 'to'"},
        )
