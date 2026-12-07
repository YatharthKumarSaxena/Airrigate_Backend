"""
SQLAlchemy Declarative Base Module.

Layer: Persistence / ORM Models.
Interacts with: All ORM model modules and Alembic `env.py`.

Responsibilities:
    - Provide a shared `DeclarativeBase` with consistent SQLAlchemy constraint
      naming conventions so Alembic generates deterministic constraint/index names.

Does NOT own:
    - Engine or session lifecycle (owned by `app.configs.database`).
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, MetaData
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

# Explicit naming conventions guarantee predictable constraint names across
# PostgreSQL migrations and rollbacks.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class UtcDateTimeColumn(TypeDecorator[datetime]):
    """
    Timezone-aware `DateTime(timezone=True)` column decorator normalized to UTC.

    Why this exists:
        1. On bind (`process_bind_param`), strictly rejects naive datetimes and
           normalizes aware datetimes to `timezone.utc`.
        2. On result (`process_result_value`), PostgreSQL `TIMESTAMPTZ` already
           returns tz-aware datetimes (normalized to UTC), while SQLite strips
           `tzinfo` on storage; attaching `timezone.utc` restores the UTC marker
           consistently for test suites running on SQLite.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self,
        value: datetime | None,
        dialect: Dialect,  # noqa: ARG002
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Cannot persist timezone-naive datetime into UTC column.")
        return value.astimezone(timezone.utc)

    def process_result_value(
        self,
        value: datetime | None,
        dialect: Dialect,  # noqa: ARG002
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    """
    Base class inherited by all Airrigate SQLAlchemy ORM models.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
