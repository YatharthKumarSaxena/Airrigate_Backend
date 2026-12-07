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
        """
        Validate and normalize a Python `datetime` to UTC before SQL binding.

        Why this check is mandatory:
            Prevents naive timestamps from silently entering the persistence
            layer as UTC if any code path bypasses schema/service validation.

        Parameters:
            value (datetime | None): Incoming datetime value to store, or None.
            dialect (Dialect): Target SQLAlchemy dialect (PostgreSQL or SQLite).

        Returns:
            datetime | None: Timezone-aware datetime converted to `timezone.utc`.

        Raises:
            ValueError: If `value` is timezone-naive.
        """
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
        """
        Ensure timestamps read from SQL rows are always UTC-aware `datetime` objects.

        Parameters:
            value (datetime | None): Raw datetime returned by the DB driver.
            dialect (Dialect): Active SQLAlchemy dialect.

        Returns:
            datetime | None: UTC-normalized timezone-aware datetime, or None.
        """
        if value is None:
            return None
        if value.tzinfo is None:
            # SQLite drops tzinfo on storage; restore UTC for the stored instant.
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    """
    Base class inherited by all Airrigate SQLAlchemy ORM models.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
