"""
PostgreSQL Device Repository Module.

Layer: Persistence / PostgreSQL Repository.
Interacts with: `Device`, `Zone` ORM models and SQLAlchemy `Session`.

Responsibilities:
    - Fetch individual devices, list devices within a zone, and resolve all
      devices belonging to a farm in a single query during telemetry ingestion.
    - Provide idempotent upsert helper for `scripts/seed.py`.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device_model import Device
from app.models.zone_model import Zone


class PostgresDeviceRepository:
    """
    Concrete SQLAlchemy repository for `devices` table access.
    """

    def __init__(self, session: Session) -> None:
        """
        Parameters:
            session (Session): Active SQLAlchemy session.
        """
        self._session = session

    def get_by_id(self, device_id: str) -> Device | None:
        """
        Fetch a sensor device by its string identifier.

        Parameters:
            device_id (str): Device ID (e.g., `"GA-Z1-FLOW"`).

        Returns:
            Device | None: Matching `Device` ORM entity or None.
        """
        return self._session.scalar(select(Device).where(Device.id == device_id))

    def get_farm_device_map(self, farm_id: int) -> dict[str, Device]:
        """
        Load all devices belonging to `farm_id` keyed by `device.id`.

        Why batch-load a lookup map:
            A single `POST /telemetry` batch can carry up to 500 readings.
            Pre-loading the farm's devices in one indexed join (`zones.farm_id`)
            eliminates up to 500 per-reading `SELECT` round trips and enforces
            cross-farm isolation (`unknown_device` if a device belongs elsewhere).

        Parameters:
            farm_id (int): Authenticated farm's primary key.

        Returns:
            dict[str, Device]: Mapping of `device_id -> Device` for this farm.
        """
        stmt = (
            select(Device)
            .join(Zone, Device.zone_id == Zone.id)
            .where(Zone.farm_id == farm_id)
        )
        devices = list(self._session.scalars(stmt).all())
        return {device.id: device for device in devices}

    def list_by_zone(self, zone_id: int) -> list[Device]:
        """
        List all devices installed in a zone, ordered deterministically by `id`.

        Parameters:
            zone_id (int): Parent zone primary key.

        Returns:
            list[Device]: Devices belonging to `zone_id`.
        """
        stmt = select(Device).where(Device.zone_id == zone_id).order_by(Device.id.asc())
        return list(self._session.scalars(stmt).all())

    def upsert(self, device_id: str, zone_id: int, device_type: str) -> Device:
        """
        Insert or update a device keyed by `device_id` for idempotent seeding.

        Parameters:
            device_id (str): Unique hardware/logical device identifier.
            zone_id (int): Parent zone primary key.
            device_type (str): `'flow_meter'` or `'soil_moisture'`.

        Returns:
            Device: Persisted and flushed `Device` ORM entity.
        """
        existing = self.get_by_id(device_id)
        if existing is not None:
            existing.zone_id = zone_id
            existing.type = device_type
            self._session.flush()
            return existing

        device = Device(id=device_id, zone_id=zone_id, type=device_type)
        self._session.add(device)
        self._session.flush()
        return device
