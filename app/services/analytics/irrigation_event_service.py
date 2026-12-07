"""
Irrigation Event Segmentation Service Module.

Layer: Domain Service (Time-Series Analytics).
Interacts with: `ReadingRepositoryProtocol`, `Settings`, and `datetime_utils`.

Responsibilities:
    - Segment flow-meter readings into discrete irrigation events:
        * An event is a continuous sequence of readings with `value > 0`.
        * A reading with `value == 0` terminates the active event.
        * A missing reading (gap > 15 minutes between consecutive readings)
          terminates the active event; if the subsequent reading has `value > 0`,
          it begins a new event.
        * A single positive reading flanked by zeros/gaps is a valid 1-reading event.
    - Filter detected events by the farm-local calendar date of `event.start`,
      fetching surrounding readings so events crossing midnight boundaries are
      never truncated prematurely.
"""

from collections import defaultdict
from datetime import date, timedelta

from app.configs.constants import DeviceType
from app.configs.settings import Settings
from app.models.reading_model import Reading
from app.models.zone_model import Zone
from app.repositories.interfaces.base_interfaces import ReadingRepositoryProtocol
from app.schemas.zone_schema import IrrigationEventResponse, ZoneIrrigationEventsResponse
from app.utils.datetime_utils import get_zone_info, local_date_bounds_to_utc


class IrrigationEventService:
    """
    Service identifying continuous irrigation events from flow-meter readings.
    """

    def __init__(
        self,
        reading_repo: ReadingRepositoryProtocol,
        settings: Settings,
    ) -> None:
        """
        Parameters:
            reading_repo (ReadingRepositoryProtocol): Repository fetching ordered flow readings.
            settings (Settings): Config providing `event_max_interval_minutes` (default 15).
        """
        self._reading_repo = reading_repo
        self._settings = settings

    def get_zone_irrigation_events(
        self,
        zone: Zone,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> ZoneIrrigationEventsResponse:
        """
        Detect irrigation events for `zone` and optionally filter by local start date.

        Boundary Handling Design:
            Date filtering is evaluated against the **farm-local date of the
            event's `start` timestamp**. To avoid slicing an event that starts
            before midnight (e.g., 23:45 local) and continues past 00:00, we
            pad the UTC database query by 1 day around the requested local range
            before running the state machine, then filter resulting events by
            `event.start.astimezone(farm_tz).date()`.

        Parameters:
            zone (Zone): Zone ORM entity with `zone.farm` eagerly loaded.
            from_date (date | None): Optional inclusive local start date filter.
            to_date (date | None): Optional inclusive local end date filter.

        Returns:
            ZoneIrrigationEventsResponse: Chronologically ordered irrigation events.
        """
        farm_tz = get_zone_info(zone.farm.timezone)

        # Fetch flow readings with a 1-day boundary buffer when date filters exist
        # so multi-hour events crossing midnight or range boundaries remain intact.
        query_from_utc = None
        query_to_utc_excl = None
        if from_date is not None:
            start_utc, _ = local_date_bounds_to_utc(from_date, from_date, farm_tz)
            query_from_utc = start_utc - timedelta(days=1)
        if to_date is not None:
            _, end_utc_excl = local_date_bounds_to_utc(to_date, to_date, farm_tz)
            query_to_utc_excl = end_utc_excl + timedelta(days=1)

        flow_readings = self._reading_repo.list_by_zone_ordered(
            zone_id=zone.id,
            from_ts=query_from_utc,
            to_ts_exclusive=query_to_utc_excl,
            device_type=DeviceType.FLOW_METER.value,
        )

        # Group readings per flow-meter device in case a zone ever has >1 meter.
        readings_by_device: dict[str, list[Reading]] = defaultdict(list)
        for reading in flow_readings:
            readings_by_device[reading.device_id].append(reading)

        max_step = timedelta(minutes=self._settings.event_max_interval_minutes)
        detected_events: list[IrrigationEventResponse] = []

        for device_readings in readings_by_device.values():
            detected_events.extend(self._segment_events(device_readings, max_step))

        detected_events.sort(key=lambda ev: (ev.start, ev.end))

        # Apply exact local-date filter using each event's start timestamp.
        filtered_events: list[IrrigationEventResponse] = []
        for event in detected_events:
            local_start_date = event.start.astimezone(farm_tz).date()
            if from_date is not None and local_start_date < from_date:
                continue
            if to_date is not None and local_start_date > to_date:
                continue
            filtered_events.append(event)

        return ZoneIrrigationEventsResponse(
            zone_id=zone.id,
            timezone=zone.farm.timezone,
            events=filtered_events,
        )

    @staticmethod
    def _segment_events(
        readings: list[Reading],
        max_step: timedelta,
    ) -> list[IrrigationEventResponse]:
        """
        Segment a single flow-meter's chronologically ordered readings into events.

        Parameters:
            readings (list[Reading]): Readings sorted ascending by `(ts, id)`.
            max_step (timedelta): Maximum allowed delta between consecutive
                positive readings (15 minutes).

        Returns:
            list[IrrigationEventResponse]: Detected irrigation events.
        """
        events: list[IrrigationEventResponse] = []
        current_run: list[Reading] = []

        def _flush_current_run() -> None:
            """Finalize the active positive-flow run into an `IrrigationEventResponse`."""
            if not current_run:
                return
            events.append(
                IrrigationEventResponse(
                    start=current_run[0].ts,
                    end=current_run[-1].ts,
                    readings=len(current_run),
                    total_litres=round(sum(item.value for item in current_run), 2),
                )
            )

        for reading in readings:
            if reading.value <= 0:
                # Zero-flow reading ends any ongoing irrigation event.
                _flush_current_run()
                current_run = []
                continue

            if not current_run:
                current_run = [reading]
                continue

            # A missing slot (> 15 min gap) splits the run even though both
            # readings are positive; the current reading begins a new event.
            if (reading.ts - current_run[-1].ts) <= max_step:
                current_run.append(reading)
            else:
                _flush_current_run()
                current_run = [reading]

        _flush_current_run()
        return events
