"""
PostgreSQL Repository Implementations Package.

Exports concrete SQLAlchemy 2.x repositories tailored for PostgreSQL
(`ON CONFLICT DO NOTHING`, JSONB storage, and composite index keyset pagination).
"""

from app.repositories.postgres.device_repository import PostgresDeviceRepository
from app.repositories.postgres.farm_repository import PostgresFarmRepository
from app.repositories.postgres.reading_repository import PostgresReadingRepository
from app.repositories.postgres.rejection_repository import PostgresRejectionRepository
from app.repositories.postgres.zone_repository import PostgresZoneRepository

__all__ = [
    "PostgresFarmRepository",
    "PostgresZoneRepository",
    "PostgresDeviceRepository",
    "PostgresReadingRepository",
    "PostgresRejectionRepository",
]
