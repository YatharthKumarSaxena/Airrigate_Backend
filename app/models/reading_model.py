"""
Reading ORM Model Module.

Layer: Persistence / ORM Models.
Interacts with: `Device` and `ReadingRepository`.

Responsibilities:
    - Persist validated sensor telemetry readings (`readings` table) with UTC
      timezone-aware timestamps.
    - Enforce database-level idempotency via `UNIQUE (device_id, seq)`.
    - Provide composite indexing on `(device_id, ts, id)` for time-range queries,
      deterministic cursor pagination, gap analysis, and zone analytics.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UtcDateTimeColumn

if TYPE_CHECKING:
    from app.models.device_model import Device


class Reading(Base):
    """
    Database entity representing a single validated 15-minute sensor reading.

    Attributes:
        id (int): Monotonic surrogate primary key used as a deterministic cursor
            tie-breaker when two readings share the same `ts`.
        device_id (str): Foreign key referencing `devices.id`.
        seq (int): Monotonic per-device sequence counter emitted by the sensor.
        ts (datetime): UTC-normalized timezone-aware measurement timestamp.
        value (float): Measured litres (flow_meter) or percentage (soil_moisture).
        created_at (datetime): Server UTC timestamp recording when the row was stored.
    """

    __tablename__ = "readings"
    __table_args__ = (
        # Mandatory idempotency constraint: concurrent or repeated uploads with
        # identical (device_id, seq) are safely skipped via ON CONFLICT DO NOTHING.
        UniqueConstraint("device_id", "seq", name="uq_readings_device_seq"),
        CheckConstraint("seq >= 0", name="seq_non_negative"),
        # Composite index covering device time-series queries and (ts, id) cursor pagination.
        Index("ix_readings_device_ts_id", "device_id", "ts", "id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    device_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    ts: Mapped[datetime] = mapped_column(UtcDateTimeColumn(), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTimeColumn(),
        server_default=func.now(),
        nullable=False,
    )

    device: Mapped["Device"] = relationship(back_populates="readings")
