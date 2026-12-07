"""
PostgreSQL Zone Repository Module.

Layer: Persistence / PostgreSQL Repository.
Interacts with: `Zone`, `Farm` ORM models and SQLAlchemy `Session`.

Responsibilities:
    - Fetch zones with their parent farm (needed for IANA timezone resolution).
    - Provide idempotent upsert helper for `scripts/seed.py`.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.zone_model import Zone


class PostgresZoneRepository:
    """
    Concrete SQLAlchemy repository for `zones` table access.
    """

    def __init__(self, session: Session) -> None:
        """
        Parameters:
            session (Session): Active SQLAlchemy session.
        """
        self._session = session

    def get_by_id(self, zone_id: int) -> Zone | None:
        """
        Fetch a zone by primary key.

        Parameters:
            zone_id (int): Numeric zone identifier.

        Returns:
            Zone | None: Matching `Zone` or None.
        """
        return self._session.scalar(select(Zone).where(Zone.id == zone_id))

    def get_with_farm(self, zone_id: int) -> Zone | None:
        """
        Fetch a zone eagerly joined with its parent `Farm`.

        Why eager join:
            Zone analytics (`/daily` and `/irrigation-events`) require the
            parent farm's `timezone` to convert UTC timestamps into local dates.
            `joinedload` avoids an extra N+1 query.

        Parameters:
            zone_id (int): Numeric zone identifier.

        Returns:
            Zone | None: `Zone` with `zone.farm` populated, or None if missing.
        """
        stmt = select(Zone).options(joinedload(Zone.farm)).where(Zone.id == zone_id)
        return self._session.scalar(stmt)

    def upsert_by_farm_and_name(
        self,
        farm_id: int,
        name: str,
        area_hectares: float,
    ) -> Zone:
        """
        Insert or update a zone keyed by `(farm_id, name)` for idempotent seeding.

        Parameters:
            farm_id (int): Owning farm primary key.
            name (str): Zone display name within the farm.
            area_hectares (float): Positive physical area in hectares.

        Returns:
            Zone: Persisted and flushed `Zone` ORM entity.
        """
        stmt = select(Zone).where(Zone.farm_id == farm_id, Zone.name == name)
        existing = self._session.scalar(stmt)
        if existing is not None:
            existing.area_hectares = area_hectares
            self._session.flush()
            return existing

        zone = Zone(farm_id=farm_id, name=name, area_hectares=area_hectares)
        self._session.add(zone)
        self._session.flush()
        return zone
