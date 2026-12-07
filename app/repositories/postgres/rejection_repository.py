"""
PostgreSQL Rejection Repository Module.

Layer: Persistence / PostgreSQL Repository.
Interacts with: `Rejection` ORM model and SQLAlchemy `Session`.

Responsibilities:
    - Persist rejected telemetry payloads in bulk.
    - Query rejections for a farm with optional `reason` filtering.
"""

from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.models.rejection_model import Rejection


class PostgresRejectionRepository:
    """
    Concrete SQLAlchemy repository for `rejections` table operations.
    """

    def __init__(self, session: Session) -> None:
        """
        Parameters:
            session (Session): Active SQLAlchemy session.
        """
        self._session = session

    def bulk_insert(self, records: list[dict[str, Any]]) -> None:
        """
        Persist rejected telemetry payloads in a single bulk SQL INSERT.

        Parameters:
            records (list[dict[str, Any]]): List of rejection dicts containing
                `farm_id`, `received_at`, `raw_payload`, and `reason`.

        Returns:
            None
        """
        if not records:
            return

        self._session.execute(insert(Rejection).values(records))

    def list_by_farm(
        self,
        farm_id: int,
        reason: str | None = None,
        limit: int = 100,
    ) -> list[Rejection]:
        """
        Fetch rejection audit records for a farm ordered newest-first.

        Parameters:
            farm_id (int): Owning farm primary key.
            reason (str | None): Optional canonical rejection reason filter.
            limit (int): Maximum rows to return.

        Returns:
            list[Rejection]: Matching `Rejection` records ordered by
                `received_at DESC, id DESC`.
        """
        stmt = select(Rejection).where(Rejection.farm_id == farm_id)
        if reason is not None:
            stmt = stmt.where(Rejection.reason == reason)

        stmt = stmt.order_by(Rejection.received_at.desc(), Rejection.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())
