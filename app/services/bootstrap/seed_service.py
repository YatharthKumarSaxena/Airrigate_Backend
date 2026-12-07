"""
Idempotent Seed Service Module.

Layer: Domain Service (Bootstrap).
Interacts with: `PostgresFarmRepository`, `PostgresZoneRepository`,
    `PostgresDeviceRepository`, `app.utils.security`, and `data/seed.json`.

Responsibilities:
    - Parse farm/zone/device hierarchy definitions from `seed.json`.
    - Validate IANA timezones and supported device types before persisting.
    - Hash plaintext gateway keys via HMAC-SHA256 before storing farms.
    - Upsert entities idempotently inside a single database transaction so
      repeated executions never duplicate farms, zones, or devices.
"""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.configs.constants import DeviceType
from app.repositories.postgres.device_repository import PostgresDeviceRepository
from app.repositories.postgres.farm_repository import PostgresFarmRepository
from app.repositories.postgres.zone_repository import PostgresZoneRepository
from app.utils.datetime_utils import get_zone_info
from app.utils.security import hash_gateway_key


@dataclass(frozen=True)
class SeedSummary:
    """Counts of entities processed during a seed run."""

    farms_processed: int
    zones_processed: int
    devices_processed: int


class SeedService:
    """
    Service responsible for loading `seed.json` into PostgreSQL idempotently.
    """

    def __init__(self, session: Session, gateway_key_pepper: str) -> None:
        """
        Parameters:
            session (Session): Active SQLAlchemy session.
            gateway_key_pepper (str): Pepper used to hash farm gateway keys.
        """
        self._session = session
        self._pepper = gateway_key_pepper
        self._farm_repo = PostgresFarmRepository(session)
        self._zone_repo = PostgresZoneRepository(session)
        self._device_repo = PostgresDeviceRepository(session)

    def seed_from_file(self, seed_path: Path) -> SeedSummary:
        """
        Read a `seed.json` file and idempotently upsert farms, zones, and devices.

        Parameters:
            seed_path (Path): Filesystem path to `seed.json`.

        Returns:
            SeedSummary: Counts of processed farms, zones, and devices.

        Raises:
            FileNotFoundError: If `seed_path` does not exist.
            ValueError: If `seed.json` contains invalid timezones or device types.
        """
        if not seed_path.exists():
            raise FileNotFoundError(f"Seed file not found: {seed_path}")

        raw_data: dict[str, Any] = json.loads(seed_path.read_text(encoding="utf-8"))
        return self.seed_from_dict(raw_data)

    def seed_from_dict(self, data: dict[str, Any]) -> SeedSummary:
        """
        Idempotently persist farms, zones, and devices from an in-memory dictionary.

        Why separate `seed_from_dict`:
            Allows automated tests to seed custom test topologies cleanly without
            writing temporary JSON files on disk.

        Parameters:
            data (dict[str, Any]): Parsed dictionary matching `seed.json` structure.

        Returns:
            SeedSummary: Counts of processed farms, zones, and devices.
        """
        farms_processed = 0
        zones_processed = 0
        devices_processed = 0

        for farm_entry in data.get("farms", []):
            # Validate IANA timezone early before writing any database rows.
            get_zone_info(farm_entry["timezone"])
            key_hash = hash_gateway_key(
                raw_key=farm_entry["gateway_key"],
                pepper=self._pepper,
            )

            farm = self._farm_repo.upsert_by_name(
                name=farm_entry["name"],
                timezone_name=farm_entry["timezone"],
                gateway_key_hash=key_hash,
            )
            farms_processed += 1

            for zone_entry in farm_entry.get("zones", []):
                zone = self._zone_repo.upsert_by_farm_and_name(
                    farm_id=farm.id,
                    name=zone_entry["name"],
                    area_hectares=float(zone_entry["area_hectares"]),
                )
                zones_processed += 1

                for device_entry in zone_entry.get("devices", []):
                    device_type = DeviceType(device_entry["type"])
                    self._device_repo.upsert(
                        device_id=device_entry["id"],
                        zone_id=zone.id,
                        device_type=device_type.value,
                    )
                    devices_processed += 1

        self._session.commit()
        return SeedSummary(
            farms_processed=farms_processed,
            zones_processed=zones_processed,
            devices_processed=devices_processed,
        )
