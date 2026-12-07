"""
Daily Zone Analytics Service Module.

Layer: Domain Service (Time-Series Analytics).
Interacts with: `DeviceRepositoryProtocol`, `ReadingRepositoryProtocol`,
    `Settings`, and `datetime_utils`.

Responsibilities:
    - Group zone readings into calendar days using the FARM'S IANA LOCAL
      TIMEZONE (never UTC calendar days).
    - Compute per-day `water_litres`, `avg_moisture`, `min_moisture`, and
      per-device `completeness` (`received / 96 * 100`, rounded to 1 decimal).
    - Ensure days with zero readings in a requested date range still appear
      with `water_litres=0.0`, null moisture stats, and `0.0%` completeness.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from app.configs.constants import DeviceType
from app.configs.settings import Settings
from app.models.zone_model import Zone
from app.repositories.interfaces.base_interfaces import (
    DeviceRepositoryProtocol,
    ReadingRepositoryProtocol,
)
from app.schemas.zone_schema import (
    DailyZoneSummaryResponse,
    DeviceCompletenessResponse,
    ZoneDailyResponse,
)
from app.utils.datetime_utils import get_zone_info, local_date_bounds_to_utc


class DailyAnalyticsService:
    """
    Service computing farm-local daily water, moisture, and completeness summaries.
    """

    def __init__(
        self,
        device_repo: DeviceRepositoryProtocol,
        reading_repo: ReadingRepositoryProtocol,
        settings: Settings,
    ) -> None:
        """
        Parameters:
            device_repo (DeviceRepositoryProtocol): Repository listing zone devices.
            reading_repo (ReadingRepositoryProtocol): Repository fetching zone readings.
            settings (Settings): Config providing `expected_daily_readings_per_device` (96).
        """
        self._device_repo = device_repo
        self._reading_repo = reading_repo
        self._settings = settings

    def get_zone_daily_summary(
        self,
        zone: Zone,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> ZoneDailyResponse:
        """
        Compute daily zone rollups grouped in `zone.farm.timezone`.

        Parameters:
            zone (Zone): Zone ORM entity with `zone.farm` eagerly loaded.
            from_date (date | None): Optional inclusive local start date.
            to_date (date | None): Optional inclusive local end date.

        Returns:
            ZoneDailyResponse: Daily summaries sorted ascending by local date.
        """
        farm_tz = get_zone_info(zone.farm.timezone)
        devices = self._device_repo.list_by_zone(zone.id)
        device_type_by_id: dict[str, DeviceType] = {
            device.id: DeviceType(device.type) for device in devices
        }

        # Convert provided farm-local date filters into UTC bounds so PostgreSQL
        # uses the (device_id, ts, id) index without sacrificing local-day accuracy.
        start_utc: datetime | None = None
        end_utc_exclusive: datetime | None = None
        if from_date is not None:
            start_utc = datetime.combine(from_date, time.min, tzinfo=farm_tz).astimezone(
                timezone.utc
            )
        if to_date is not None:
            end_utc_exclusive = datetime.combine(
                to_date + timedelta(days=1),
                time.min,
                tzinfo=farm_tz,
            ).astimezone(timezone.utc)

        if from_date is not None and to_date is not None:
            start_utc, end_utc_exclusive = local_date_bounds_to_utc(
                from_date=from_date,
                to_date=to_date,
                farm_tz=farm_tz,
            )

        readings = self._reading_repo.list_by_zone_ordered(
            zone_id=zone.id,
            from_ts=start_utc,
            to_ts_exclusive=end_utc_exclusive,
        )

        # Bucket readings by farm-local calendar date.
        flow_totals: dict[date, float] = defaultdict(float)
        moisture_buckets: dict[date, list[float]] = defaultdict(list)
        device_counts: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        observed_dates: list[date] = []

        for reading in readings:
            local_day = reading.ts.astimezone(farm_tz).date()
            observed_dates.append(local_day)
            device_counts[local_day][reading.device_id] += 1

            dev_type = device_type_by_id.get(reading.device_id)
            if dev_type == DeviceType.FLOW_METER:
                flow_totals[local_day] += reading.value
            elif dev_type == DeviceType.SOIL_MOISTURE:
                moisture_buckets[local_day].append(reading.value)

        # Determine the continuous calendar date span to emit.
        effective_start, effective_end = self._resolve_date_span(
            from_date=from_date,
            to_date=to_date,
            observed_dates=observed_dates,
        )
        if effective_start is None or effective_end is None:
            return ZoneDailyResponse(
                zone_id=zone.id,
                timezone=zone.farm.timezone,
                days=[],
            )

        expected_count = self._settings.expected_daily_readings_per_device
        days_output: list[DailyZoneSummaryResponse] = []

        current_day = effective_start
        while current_day <= effective_end:
            moist_vals = moisture_buckets.get(current_day, [])
            avg_moisture = (
                round(sum(moist_vals) / len(moist_vals), 1) if moist_vals else None
            )
            min_moisture = round(min(moist_vals), 1) if moist_vals else None

            completeness = [
                DeviceCompletenessResponse(
                    device_id=device.id,
                    received_readings=device_counts[current_day][device.id],
                    expected_readings=expected_count,
                    percentage=round(
                        (device_counts[current_day][device.id] / expected_count) * 100.0,
                        1,
                    ),
                )
                for device in devices
            ]

            days_output.append(
                DailyZoneSummaryResponse(
                    date=current_day,
                    water_litres=round(flow_totals.get(current_day, 0.0), 2),
                    avg_moisture=avg_moisture,
                    min_moisture=min_moisture,
                    completeness=completeness,
                )
            )
            current_day += timedelta(days=1)

        return ZoneDailyResponse(
            zone_id=zone.id,
            timezone=zone.farm.timezone,
            days=days_output,
        )

    @staticmethod
    def _resolve_date_span(
        from_date: date | None,
        to_date: date | None,
        observed_dates: list[date],
    ) -> tuple[date | None, date | None]:
        """
        Determine inclusive `(start_date, end_date)` covering empty days in range.

        Parameters:
            from_date (date | None): Caller-supplied lower local date filter.
            to_date (date | None): Caller-supplied upper local date filter.
            observed_dates (list[date]): Local dates observed in fetched readings.

        Returns:
            tuple[date | None, date | None]: Resolved inclusive bounds, or `(None, None)`
                when no filter was supplied and the zone has no readings yet.
        """
        if from_date is not None and to_date is not None:
            return from_date, to_date

        if not observed_dates:
            if from_date is not None and to_date is None:
                return from_date, from_date
            if to_date is not None and from_date is None:
                return to_date, to_date
            return None, None

        min_obs = min(observed_dates)
        max_obs = max(observed_dates)
        start = from_date if from_date is not None else min_obs
        end = to_date if to_date is not None else max_obs
        if start > end:
            return None, None
        return start, end
