"""
Device ORM Model Module.

Layer: Persistence / ORM Models.
Interacts with: `Zone`, `Reading`, and `DeviceRepository`.

Responsibilities:
    - Represent physical field sensors (`devices` table) identified by string IDs
      (e.g., `GA-Z1-FLOW`) and constrained to supported `DeviceType` values.
"""

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.reading_model import Reading
    from app.models.zone_model import Zone


class Device(Base):
    """
    Database entity representing an irrigation sensor installed in a zone.

    Attributes:
        id (str): Hardware/logical string identifier (e.g., "GA-Z1-FLOW").
        zone_id (int): Foreign key referencing the parent `zones.id`.
        type (str): Sensor category constrained to `flow_meter` or `soil_moisture`.
    """

    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint(
            "type IN ('flow_meter', 'soil_moisture')",
            name="device_type_valid",
        ),
        Index("ix_devices_zone_id", "zone_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    zone_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("zones.id", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)

    zone: Mapped["Zone"] = relationship(back_populates="devices")
    readings: Mapped[list["Reading"]] = relationship(
        back_populates="device",
        cascade="all, delete-orphan",
    )
