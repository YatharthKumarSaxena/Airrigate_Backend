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

    def get_by_id(self, farm_id: int) -> Farm | None: ...
    def get_by_gateway_key_hash(self, gateway_key_hash: str) -> Farm | None: ...


class ZoneRepositoryProtocol(Protocol):
    """Data-access contract for `Zone` hierarchy lookups."""

    def get_by_id(self, zone_id: int) -> Zone | None: ...
    def get_with_farm(self, zone_id: int) -> Zone | None: ...


class DeviceRepositoryProtocol(Protocol):
    """Data-access contract for `Device` metadata queries."""

    def get_by_id(self, device_id: str) -> Device | None: ...
    def get_farm_device_map(self, farm_id: int) -> dict[str, Device]: ...
    def list_by_zone(self, zone_id: int) -> list[Device]: ...


class ReadingRepositoryProtocol(Protocol):
    """Data-access contract for time-series `Reading` ingestion and queries."""

    def bulk_insert_ignore_conflicts(
        self,
        records: list[dict[str, Any]],
    ) -> set[tuple[str, int]]: ...

    def list_by_device_cursor(
        self,
        device_id: str,
        from_ts: datetime | None,
        to_ts: datetime | None,
        cursor_ts: datetime | None,
        cursor_id: int | None,
        limit: int,
    ) -> list[Reading]: ...

    def list_by_device_ordered(
        self,
        device_id: str,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
    ) -> list[Reading]: ...

    def list_by_zone_ordered(
        self,
        zone_id: int,
        from_ts: datetime | None = None,
        to_ts_exclusive: datetime | None = None,
        device_type: str | None = None,
    ) -> list[Reading]: ...


class RejectionRepositoryProtocol(Protocol):
    """Data-access contract for telemetry `Rejection` audit records."""

    def bulk_insert(self, records: list[dict[str, Any]]) -> None: ...

    def list_by_farm(
        self,
        farm_id: int,
        reason: str | None = None,
        limit: int = 100,
    ) -> list[Rejection]: ...
