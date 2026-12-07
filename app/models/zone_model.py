"""
Zone ORM Model Module.

Layer: Persistence / ORM Models.
Interacts with: `Farm`, `Device`, and `ZoneRepository`.

Responsibilities:
    - Represent irrigation zones (`zones` table) belonging to a parent farm.
    - Enforce positive `area_hectares` and `(farm_id, name)` uniqueness.
"""

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.device_model import Device
    from app.models.farm_model import Farm


class Zone(Base):
    """
    Database entity representing a field block irrigated as a single unit.

    Attributes:
        id (int): Surrogate primary key.
        farm_id (int): Foreign key referencing the parent `farms.id`.
        name (str): Zone display name (unique within a farm).
        area_hectares (float): Physical area of the zone (> 0).
    """

    __tablename__ = "zones"
    __table_args__ = (
        CheckConstraint("area_hectares > 0", name="area_positive"),
        UniqueConstraint("farm_id", "name", name="uq_zones_farm_name"),
        Index("ix_zones_farm_id", "farm_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    farm_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("farms.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    area_hectares: Mapped[float] = mapped_column(Float, nullable=False)

    farm: Mapped["Farm"] = relationship(back_populates="zones")
    devices: Mapped[list["Device"]] = relationship(
        back_populates="zone",
        cascade="all, delete-orphan",
    )
