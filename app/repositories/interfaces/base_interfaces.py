"""
Repository Protocol Definitions Module.

Layer: Persistence Abstraction.
Interacts with: Services (depend on these protocols) and PostgreSQL Repositories
    (implement these protocols).

Responsibilities:
    - Specify the exact data-access contract required by ingestion, analytics,
      and query services without leaking SQLAlchemy `Select` or dialect specifics.
"""

from datetime import datetime
from typing import Any, Protocol

from app.models.device_model import Device
from app.models.farm_model import Farm
from app.models.reading_model import Reading
from app.models.rejection_model import Rejection
from app.models.zone_model import Zone


class FarmRepositoryProtocol(Protocol):
    """Data-access contract for `Farm` lookup and seeding operations."""

    def get_by_id(self, farm_id: int) -> Farm | None:
        """
        Fetch a farm by primary key.

        Parameters:
            farm_id (int): Numeric farm identifier.

        Returns:
            Farm | None: Matching farm or None if absent.
        """
        ...

    def get_by_gateway_key_hash(self, gateway_key_hash: str) -> Farm | None:
        """
        Resolve a farm from the HMAC-SHA256 digest of its gateway key.

        Parameters:
            gateway_key_hash (str): 64-character hex HMAC-SHA256 digest.

        Returns:
            Farm | None: Authenticated farm or None.
        """
        ...


class ZoneRepositoryProtocol(Protocol):
    """Data-access contract for `Zone` hierarchy lookups."""

    def get_by_id(self, zone_id: int) -> Zone | None:
        """
        Fetch a zone by primary key.

        Parameters:
            zone_id (int): Numeric zone identifier.

        Returns:
            Zone | None: Matching zone or None.
        """
        ...

    def get_with_farm(self, zone_id: int) -> Zone | None:
        """
        Fetch a zone with its parent `Farm` eagerly loaded for timezone resolution.

        Parameters:
            zone_id (int): Numeric zone identifier.

        Returns:
            Zone | None: Zone with populated `.farm` relationship, or None.
        """
        ...


class DeviceRepositoryProtocol(Protocol):
    """Data-access contract for `Device` metadata queries."""

    def get_by_id(self, device_id: str) -> Device | None:
        """
        Fetch a sensor device by its string identifier.

        Parameters:
            device_id (str): Hardware/logical device ID (e.g., `"GA-Z1-FLOW"`).

        Returns:
            Device | None: Matching device or None.
        """
        ...

    def get_farm_device_map(self, farm_id: int) -> dict[str, Device]:
        """
        Load all devices belonging to a farm keyed by `device_id`.

        Parameters:
            farm_id (int): Owning farm identifier.

        Returns:
            dict[str, Device]: Lookup map of authorized devices for `farm_id`.
        """
        ...

    def list_by_zone(self, zone_id: int) -> list[Device]:
        """
        List all devices installed in a zone sorted deterministically.

        Parameters:
            zone_id (int): Parent zone identifier.

        Returns:
            list[Device]: Devices belonging to `zone_id`.
        """
        ...


class ReadingRepositoryProtocol(Protocol):
    """Data-access contract for time-series `Reading` ingestion and queries."""

    def bulk_insert_ignore_conflicts(
        self,
        records: list[dict[str, Any]],
    ) -> set[tuple[str, int]]:
        """
        Insert readings atomically while skipping duplicate `(device_id, seq)` keys.

        Parameters:
            records (list[dict[str, Any]]): Validated reading dictionaries containing
                `device_id`, `seq`, `ts`, and `value`.

        Returns:
            set[tuple[str, int]]: `(device_id, seq)` pairs newly inserted into storage.
        """
        ...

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
        Fetch up to `limit + 1` readings for keyset pagination ordered by `(ts, id)`.

        Parameters:
            device_id (str): Target sensor identifier.
            from_ts (datetime | None): Inclusive lower UTC timestamp filter.
            to_ts (datetime | None): Inclusive upper UTC timestamp filter.
            cursor_ts (datetime | None): Timestamp decoded from the cursor token.
            cursor_id (int | None): Primary key tie-breaker decoded from cursor.
            limit (int): Maximum items requested for the current page.

        Returns:
            list[Reading]: Up to `limit + 1` readings ordered by `ts ASC, id ASC`.
        """
        ...

    def list_by_device_ordered(
        self,
        device_id: str,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
    ) -> list[Reading]:
        """
        Fetch all readings for a device sorted chronologically by `(ts, id)`.

        Parameters:
            device_id (str): Target sensor identifier.
            from_ts (datetime | None): Optional inclusive lower UTC bound.
            to_ts (datetime | None): Optional inclusive upper UTC bound.

        Returns:
            list[Reading]: Chronologically ordered readings.
        """
        ...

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
            zone_id (int): Target zone identifier.
            from_ts (datetime | None): Optional inclusive lower UTC bound.
            to_ts_exclusive (datetime | None): Optional exclusive upper UTC bound.
            device_type (str | None): Optional sensor type filter.

        Returns:
            list[Reading]: Ordered readings belonging to the zone.
        """
        ...


class RejectionRepositoryProtocol(Protocol):
    """Data-access contract for telemetry `Rejection` audit records."""

    def bulk_insert(self, records: list[dict[str, Any]]) -> None:
        """
        Persist rejected telemetry payloads in bulk.

        Parameters:
            records (list[dict[str, Any]]): Rejection dictionaries with `farm_id`,
                `received_at`, `raw_payload`, and `reason`.

        Returns:
            None
        """
        ...

    def list_by_farm(
        self,
        farm_id: int,
        reason: str | None = None,
        limit: int = 100,
    ) -> list[Rejection]:
        """
        List rejected telemetry payloads for a farm ordered newest-first.

        Parameters:
            farm_id (int): Owning farm identifier.
            reason (str | None): Optional rejection reason filter.
            limit (int): Maximum number of records to return.

        Returns:
            list[Rejection]: Matching rejection audit records.
        """
        ...
