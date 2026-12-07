"""
Rejection ORM Model Module.

Layer: Persistence / ORM Models.
Interacts with: `Farm` and `RejectionRepository`.

Responsibilities:
    - Persist individual telemetry readings that failed ingestion validation
      alongside their original raw JSON payload and canonical rejection reason.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, JSON, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UtcDateTimeColumn

if TYPE_CHECKING:
    from app.models.farm_model import Farm


class Rejection(Base):
    """
    Audit record for an individual telemetry reading rejected during ingestion.

    Attributes:
        id (int): Surrogate primary key.
        farm_id (int): Foreign key referencing the authenticated `farms.id`.
        received_at (datetime): Server UTC timestamp when the batch arrived.
        raw_payload (dict[str, Any]): Unmodified JSON object from the batch request,
            stored as JSONB in PostgreSQL for inspection and debugging.
        reason (str): Canonical rejection code (`unknown_device`,
            `invalid_timestamp`, `future_timestamp`, or `out_of_range`).
    """

    __tablename__ = "rejections"
    __table_args__ = (
        # Accelerates `GET /farms/{id}/rejections` both with and without `reason` filter.
        Index("ix_rejections_farm_reason_received", "farm_id", "reason", "received_at", "id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    farm_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("farms.id", ondelete="CASCADE"),
        nullable=False,
    )
    received_at: Mapped[datetime] = mapped_column(
        UtcDateTimeColumn(),
        server_default=func.now(),
        nullable=False,
    )
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(String(64), nullable=False)

    farm: Mapped["Farm"] = relationship(back_populates="rejections")
