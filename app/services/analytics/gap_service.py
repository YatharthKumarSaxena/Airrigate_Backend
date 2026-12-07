"""
Gap Detection Analytics Service Module.

Layer: Domain Service (Time-Series Analytics).
Interacts with: `ReadingRepositoryProtocol` and `Settings`.

Responsibilities:
    - Identify missing-data periods where consecutive readings (sorted by `ts`)
      are strictly more than `gap_threshold_minutes` (30 minutes) apart.
    - Compute the count of missed 15-minute slots between `from` and `to`.
"""

from datetime import datetime, timedelta

from app.configs.settings import Settings
from app.repositories.interfaces.base_interfaces import ReadingRepositoryProtocol
from app.schemas.device_schema import DeviceGapsResponse, GapItemResponse


class GapDetectionService:
    """
    Service detecting missing 15-minute telemetry intervals for a sensor device.
    """

    def __init__(
        self,
        reading_repo: ReadingRepositoryProtocol,
        settings: Settings,
    ) -> None:
        """
        Parameters:
            reading_repo (ReadingRepositoryProtocol): Repository fetching ordered readings.
            settings (Settings): Config providing `gap_threshold_minutes` (default 30).
        """
        self._reading_repo = reading_repo
        self._settings = settings

    def get_device_gaps(
        self,
        device_id: str,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
    ) -> DeviceGapsResponse:
        """
        Scan consecutive ordered readings for `device_id` and report gaps > 30 minutes.

        Missing Reading Formula:
            Devices emit every 15 minutes (900 seconds). If two consecutive
            readings are separated by `delta` seconds (> 1800s):
                `missing_readings = int(delta // 900) - 1`
            Examples:
                - 30 min apart (00:00 -> 00:30): 1 missed slot (00:15), NOT a gap
                  because the threshold is strictly > 30 minutes.
                - 45 min apart (00:00 -> 00:45): (45 // 15) - 1 = 2 missing slots.
                - 135 min apart (07:15 -> 09:30): (135 // 15) - 1 = 8 missing slots.

        Parameters:
            device_id (str): Verified device identifier.
            from_ts (datetime | None): Optional inclusive lower UTC bound.
            to_ts (datetime | None): Optional inclusive upper UTC bound.

        Returns:
            DeviceGapsResponse: Chronological list of missing-data intervals.
        """
        readings = self._reading_repo.list_by_device_ordered(
            device_id=device_id,
            from_ts=from_ts,
            to_ts=to_ts,
        )

        threshold = timedelta(minutes=self._settings.gap_threshold_minutes)
        slot_seconds = 15 * 60
        gaps: list[GapItemResponse] = []

        for prev_reading, curr_reading in zip(readings, readings[1:]):
            delta = curr_reading.ts - prev_reading.ts
            if delta > threshold:
                missing_slots = max(1, int(delta.total_seconds() // slot_seconds) - 1)
                gaps.append(
                    GapItemResponse(
                        from_ts=prev_reading.ts,
                        to_ts=curr_reading.ts,
                        missing_readings=missing_slots,
                    )
                )

        return DeviceGapsResponse(device_id=device_id, gaps=gaps)
