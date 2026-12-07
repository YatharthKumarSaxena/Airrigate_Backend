"""
PostgreSQL Reading Repository Module.

Layer: Persistence / PostgreSQL Repository.
Interacts with: `Reading`, `Device` ORM models and SQLAlchemy `Session`.

Responsibilities:
    - Execute atomic duplicate-safe bulk inserts using PostgreSQL
      `INSERT ... ON CONFLICT (device_id, seq) DO NOTHING RETURNING ...`.
    - Execute deterministic `(ts, id)` keyset cursor pagination queries.
    - Fetch ordered time-series slices for gap detection and zone analytics.

Does NOT own:
    - Business validation rules, local timezone grouping, or event splitting
      (owned by ingestion and analytics services).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models.device_model import Device
from app.models.reading_model import Reading


class PostgresReadingRepository:
    """
    Concrete SQLAlchemy repository for time-series `readings` table operations.
    """

    def __init__(self, session: Session) -> None:
        """
        Parameters:
            session (Session): Active SQLAlchemy session.
        """
        self._session = session

    def bulk_insert_ignore_conflicts(
        self,
        records: list[dict[str, Any]],
    ) -> set[tuple[str, int]]:
        """
        Insert candidate readings atomically while ignoring duplicate `(device_id, seq)`.

        Why database-level `ON CONFLICT DO NOTHING`:
            Python-only pre-checks (`SELECT` before `INSERT`) have a classic
            TOCTOU race condition when two concurrent requests deliver the same
            reading simultaneously. Delegating conflict resolution to PostgreSQL's
            unique constraint `uq_readings_device_seq` guarantees exactly-once
            storage under concurrency, while `RETURNING` reports the exact subset
            that was newly persisted vs. skipped as duplicates.

        Parameters:
            records (list[dict[str, Any]]): Validated reading dictionaries, each
                containing `device_id`, `seq`, `ts` (UTC), and `value`.

        Returns:
            set[tuple[str, int]]: Set of `(device_id, seq)` pairs actually inserted
                by this statement (excluding conflicts).
        """
        if not records:
            return set()

        bind = self._session.get_bind()
        dialect_name = bind.dialect.name if bind is not None else "postgresql"

        # Use PostgreSQL native ON CONFLICT in production; support SQLite ON CONFLICT
        # identically if lightweight unit tests bind an in-memory SQLite engine.
        insert_fn = sqlite_insert if dialect_name == "sqlite" else pg_insert

        stmt = (
            insert_fn(Reading)
            .values(records)
            .on_conflict_do_nothing(index_elements=["device_id", "seq"])
            .returning(Reading.device_id, Reading.seq)
        )
        rows = self._session.execute(stmt).all()
        return {(row[0], row[1]) for row in rows}

    def list_by_device_cursor(
        self,
        device_id: str,
        from_ts: datetime | None,
        to_ts: datetime | None,
        cursor_ts: datetime | None,
        cursor_id: int | None,
        limit: int,
    ) -> list[Reading]:
        """
        Retrieve a keyset-paginated slice of readings for a device ordered by `(ts, id)`.

        Why `limit + 1` and row-value tuple comparison `(ts, id) > (cursor_ts, cursor_id)`:
            Fetching `limit + 1` rows tells the service whether a subsequent page
            exists without executing a separate `COUNT(*)` query. The composite
            index `ix_readings_device_ts_id` satisfies both filtering and ordering
            in a single index range scan.

        Parameters:
            device_id (str): Target sensor identifier.
            from_ts (datetime | None): Inclusive lower UTC timestamp filter.
            to_ts (datetime | None): Inclusive upper UTC timestamp filter.
            cursor_ts (datetime | None): Timestamp from the decoded pagination cursor.
            cursor_id (int | None): Tie-breaker primary key from the decoded cursor.
            limit (int): Maximum items requested for the page (repo fetches `limit + 1`).

        Returns:
            list[Reading]: Up to `limit + 1` readings ordered by `ts ASC, id ASC`.
        """
        stmt = select(Reading).where(Reading.device_id == device_id)

        if from_ts is not None:
            stmt = stmt.where(Reading.ts >= from_ts)
        if to_ts is not None:
            stmt = stmt.where(Reading.ts <= to_ts)
        if cursor_ts is not None and cursor_id is not None:
            stmt = stmt.where(tuple_(Reading.ts, Reading.id) > (cursor_ts, cursor_id))

        stmt = stmt.order_by(Reading.ts.asc(), Reading.id.asc()).limit(limit + 1)
        return list(self._session.scalars(stmt).all())

    def list_by_device_ordered(
        self,
        device_id: str,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
    ) -> list[Reading]:
        """
        Fetch all readings for a single device sorted deterministically by `(ts, id)`.

        Parameters:
            device_id (str): Target sensor identifier.
            from_ts (datetime | None): Optional inclusive lower UTC bound.
            to_ts (datetime | None): Optional inclusive upper UTC bound.

        Returns:
            list[Reading]: Chronologically ordered readings.
        """
        stmt = select(Reading).where(Reading.device_id == device_id)
        if from_ts is not None:
            stmt = stmt.where(Reading.ts >= from_ts)
        if to_ts is not None:
            stmt = stmt.where(Reading.ts <= to_ts)

        stmt = stmt.order_by(Reading.ts.asc(), Reading.id.asc())
        return list(self._session.scalars(stmt).all())

    def list_by_zone_ordered(
        self,
        zone_id: int,
        from_ts: datetime | None = None,
        to_ts_exclusive: datetime | None = None,
        device_type: str | None = None,
    ) -> list[Reading]:
        """
        Fetch readings across devices in a zone sorted by `(ts, id)`.

        Parameters:
            zone_id (int): Target zone primary key.
            from_ts (datetime | None): Optional inclusive lower UTC timestamp bound.
            to_ts_exclusive (datetime | None): Optional exclusive upper UTC timestamp bound.
            device_type (str | None): Optional filter (`'flow_meter'` or `'soil_moisture'`).

        Returns:
            list[Reading]: Chronologically ordered readings matching the zone criteria.
        """
        stmt = (
            select(Reading)
            .join(Device, Reading.device_id == Device.id)
            .where(Device.zone_id == zone_id)
        )
        if device_type is not None:
            stmt = stmt.where(Device.type == device_type)
        if from_ts is not None:
            stmt = stmt.where(Reading.ts >= from_ts)
        if to_ts_exclusive is not None:
            stmt = stmt.where(Reading.ts < to_ts_exclusive)

        stmt = stmt.order_by(Reading.ts.asc(), Reading.id.asc())
        return list(self._session.scalars(stmt).all())
