"""
Farm ORM Model Module.

Layer: Persistence / ORM Models.
Interacts with: `Zone`, `Rejection`, and `FarmRepository`.

Responsibilities:
    - Represent agricultural sites (`farms` table) with their IANA timezone and
      hashed gateway authentication key.

Does NOT own:
    - Gateway key hashing/verification logic (owned by `app.utils.security`).
"""

from typing import TYPE_CHECKING

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.rejection_model import Rejection
    from app.models.zone_model import Zone


class Farm(Base):
    """
    Database entity representing a farm equipped with an irrigation gateway.

    Attributes:
        id (int): Surrogate primary key.
        name (str): Unique human-readable farm name (e.g., "Green Acres").
        timezone (str): IANA timezone identifier (e.g., "Asia/Kolkata") used
            exclusively when projecting UTC readings onto local calendar days.
        gateway_key_hash (str): HMAC-SHA256 hex digest of the farm's gateway key.
            Indexed uniquely for O(1) authentication lookups without storing
            plaintext credentials.
    """

    __tablename__ = "farms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway_key_hash: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )

    zones: Mapped[list["Zone"]] = relationship(
        back_populates="farm",
        cascade="all, delete-orphan",
    )
    rejections: Mapped[list["Rejection"]] = relationship(
        back_populates="farm",
        cascade="all, delete-orphan",
    )
