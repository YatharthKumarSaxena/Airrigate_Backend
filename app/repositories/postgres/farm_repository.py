"""
PostgreSQL Farm Repository Module.

Layer: Persistence / PostgreSQL Repository.
Interacts with: `Farm` ORM model and SQLAlchemy `Session`.

Responsibilities:
    - Perform farm lookups by primary key or `gateway_key_hash`.
    - Provide idempotent upsert helper used by the seed script.

Does NOT own:
    - Gateway key hashing or HTTP 401/404 response formatting.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.farm_model import Farm


class PostgresFarmRepository:
    """
    Concrete SQLAlchemy repository for `farms` table access.
    """

    def __init__(self, session: Session) -> None:
        """
        Bind the repository to a request- or script-scoped SQLAlchemy session.

        Parameters:
            session (Session): Active SQLAlchemy session.
        """
        self._session = session

    def get_by_id(self, farm_id: int) -> Farm | None:
        """
        Fetch a single `Farm` by its primary key.

        Parameters:
            farm_id (int): Numeric farm identifier.

        Returns:
            Farm | None: Matching `Farm` ORM entity or None if absent.
        """
        stmt = select(Farm).where(Farm.id == farm_id)
        return self._session.scalar(stmt)

    def get_by_gateway_key_hash(self, gateway_key_hash: str) -> Farm | None:
        """
        Look up a `Farm` using the indexed HMAC-SHA256 digest of its gateway key.

        Why this exists:
            Every `POST /telemetry` request authenticates via `X-Gateway-Key`.
            Querying against the unique `ix_farms_gateway_key_hash` index
            resolves the owning farm in O(1) without exposing plaintext keys.

        Parameters:
            gateway_key_hash (str): Hexadecimal HMAC-SHA256 digest of the incoming key.

        Returns:
            Farm | None: Authenticated `Farm` or None if credentials are invalid.
        """
        stmt = select(Farm).where(Farm.gateway_key_hash == gateway_key_hash)
        return self._session.scalar(stmt)

    def upsert_by_name(self, name: str, timezone_name: str, gateway_key_hash: str) -> Farm:
        """
        Insert a farm if absent, or update its timezone/key hash if already seeded.

        Why this exists:
            Enables `scripts/seed.py` to execute repeatedly without creating
            duplicate farms or failing on unique constraints.

        Parameters:
            name (str): Unique farm name from `seed.json`.
            timezone_name (str): IANA timezone identifier (e.g., `"Asia/Kolkata"`).
            gateway_key_hash (str): HMAC-SHA256 digest of the farm's gateway key.

        Returns:
            Farm: Persisted and flushed `Farm` ORM entity with populated `id`.
        """
        existing = self._session.scalar(select(Farm).where(Farm.name == name))
        if existing is not None:
            existing.timezone = timezone_name
            existing.gateway_key_hash = gateway_key_hash
            self._session.flush()
            return existing

        farm = Farm(
            name=name,
            timezone=timezone_name,
            gateway_key_hash=gateway_key_hash,
        )
        self._session.add(farm)
        self._session.flush()
        return farm
