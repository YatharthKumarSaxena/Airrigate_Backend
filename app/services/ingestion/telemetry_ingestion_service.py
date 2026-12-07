"""
Telemetry Ingestion Service Module.

Layer: Domain Service (Ingestion).
Interacts with: `DeviceRepositoryProtocol`, `ReadingRepositoryProtocol`,
    `RejectionRepositoryProtocol`, `Settings`, and `datetime_utils`.

Responsibilities:
    - Execute the exact 5-step per-reading validation order mandated by the
      assignment specification:
        1. Device exists and belongs to the authenticated farm (`unknown_device`).
        2. `ts` is a valid ISO 8601 timestamp with timezone (`invalid_timestamp`).
        3. `ts` is <= server UTC time + 5 minutes (`future_timestamp`).
        4. `value` is finite and within device-type bounds (`out_of_range`).
        5. `(device_id, seq)` is not already stored (skip as duplicate).
    - Isolate failures per reading so one bad record never aborts valid items.
    - Persist rejections with original `raw_payload` and original batch index.
    - Persist valid candidates atomically via PostgreSQL `ON CONFLICT DO NOTHING`.

Does NOT own:
    - Gateway key authentication (HTTP 401) or batch size > 500 guard (HTTP 413),
      which execute earlier in the dependency/controller layer.
"""

from datetime import datetime, timedelta, timezone
import logging
import math
from typing import Any

from sqlalchemy.orm import Session

from app.configs.constants import (
    VALUE_BOUNDS_BY_DEVICE_TYPE,
    DeviceType,
    RejectionReason,
)
from app.configs.settings import Settings
from app.models.device_model import Device
from app.models.farm_model import Farm
from app.repositories.interfaces.base_interfaces import (
    DeviceRepositoryProtocol,
    ReadingRepositoryProtocol,
    RejectionRepositoryProtocol,
)
from app.schemas.telemetry_schema import RejectedReadingItem, TelemetryBatchResponse
from app.utils.datetime_utils import parse_aware_iso8601_to_utc

logger = logging.getLogger("airrigate.ingestion")


class TelemetryIngestionService:
    """
    Core domain service orchestrating fault-tolerant telemetry batch ingestion.
    """

    def __init__(
        self,
        session: Session,
        device_repo: DeviceRepositoryProtocol,
        reading_repo: ReadingRepositoryProtocol,
        rejection_repo: RejectionRepositoryProtocol,
        settings: Settings,
    ) -> None:
        """
        Parameters:
            session (Session): Active request-scoped database session for transaction commit.
            device_repo (DeviceRepositoryProtocol): Repository loading farm devices.
            reading_repo (ReadingRepositoryProtocol): Repository executing conflict-safe inserts.
            rejection_repo (RejectionRepositoryProtocol): Repository storing rejected payloads.
            settings (Settings): Typed runtime config (skew tolerance, etc.).
        """
        self._session = session
        self._device_repo = device_repo
        self._reading_repo = reading_repo
        self._rejection_repo = rejection_repo
        self._settings = settings

    def ingest_batch(
        self,
        farm: Farm,
        raw_readings: list[dict[str, Any]],
        server_now_utc: datetime | None = None,
    ) -> TelemetryBatchResponse:
        """
        Validate and persist a batch of raw telemetry readings for `farm`.

        Parameters:
            farm (Farm): Farm authenticated via `X-Gateway-Key`.
            raw_readings (list[dict[str, Any]]): Raw JSON reading objects from the
                request body, validated individually in original order.
            server_now_utc (datetime | None): Optional clock override for
                deterministic testing; defaults to `datetime.now(timezone.utc)`.

        Returns:
            TelemetryBatchResponse: Counts of newly accepted readings, skipped
                duplicates, and indexed rejection summaries.

        Side Effects:
            Inserts accepted rows into `readings` (via `ON CONFLICT DO NOTHING`),
            inserts rejected rows into `rejections`, and commits the transaction.
        """
        received_at = server_now_utc or datetime.now(timezone.utc)
        max_future_ts = received_at + timedelta(
            minutes=self._settings.future_timestamp_skew_minutes
        )

        # Preload all devices belonging to the authenticated farm in a single query.
        # Devices owned by *other* farms are intentionally absent from this map so
        # cross-farm spoofing fails Rule 1 with `unknown_device`.
        farm_devices: dict[str, Device] = self._device_repo.get_farm_device_map(farm.id)

        candidate_readings: list[dict[str, Any]] = []
        seen_batch_keys: set[tuple[str, int]] = set()
        intra_batch_duplicates = 0

        rejection_rows: list[dict[str, Any]] = []
        rejected_items: list[RejectedReadingItem] = []

        for index, raw_payload in enumerate(raw_readings):
            # Validate each reading independently in exact specification order (Rules 1-4).
            validated, rejection_reason = self._validate_single_reading(
                raw_payload=raw_payload,
                farm_devices=farm_devices,
                max_future_ts=max_future_ts,
            )

            if rejection_reason is not None:
                rejected_items.append(
                    RejectedReadingItem(index=index, reason=rejection_reason.value)
                )
                rejection_rows.append(
                    {
                        "farm_id": farm.id,
                        "received_at": received_at,
                        "raw_payload": raw_payload,
                        "reason": rejection_reason.value,
                    }
                )
                continue

            assert validated is not None
            dedup_key = (validated["device_id"], validated["seq"])

            # Catch intra-batch duplicates (same (device_id, seq) repeated within
            # a single HTTP request) before issuing PostgreSQL ON CONFLICT.
            if dedup_key in seen_batch_keys:
                intra_batch_duplicates += 1
                continue

            seen_batch_keys.add(dedup_key)
            candidate_readings.append(validated)

        # Persist valid readings atomically; PostgreSQL resolves any conflicts
        # against existing rows or concurrent requests via UNIQUE (device_id, seq).
        inserted_keys = self._reading_repo.bulk_insert_ignore_conflicts(candidate_readings)
        accepted_count = len(inserted_keys)
        db_duplicates = len(candidate_readings) - accepted_count
        total_duplicates = intra_batch_duplicates + db_duplicates

        # Persist all rejections in the same transaction for auditability.
        self._rejection_repo.bulk_insert(rejection_rows)
        self._session.commit()

        logger.info(
            "Processed telemetry batch",
            extra={
                "fields": {
                    "farm_id": farm.id,
                    "batch_size": len(raw_readings),
                    "accepted": accepted_count,
                    "duplicates": total_duplicates,
                    "rejected": len(rejected_items),
                }
            },
        )

        return TelemetryBatchResponse(
            accepted=accepted_count,
            duplicates=total_duplicates,
            rejected=rejected_items,
        )

    def _validate_single_reading(
        self,
        raw_payload: dict[str, Any],
        farm_devices: dict[str, Device],
        max_future_ts: datetime,
    ) -> tuple[dict[str, Any] | None, RejectionReason | None]:
        """
        Evaluate Rules 1 through 4 in strict order and stop at the first failure.

        Parameters:
            raw_payload (dict[str, Any]): Unmodified single reading object.
            farm_devices (dict[str, Device]): Authorized devices mapped by `device_id`.
            max_future_ts (datetime): Upper UTC timestamp bound (`now + 5 minutes`).

        Returns:
            tuple[dict[str, Any] | None, RejectionReason | None]:
                `(normalized_record, None)` if valid, else `(None, RejectionReason)`.
        """
        # Rule 1: Device must exist and belong to the authenticated gateway's farm.
        raw_device_id = raw_payload.get("device_id")
        if not isinstance(raw_device_id, str) or raw_device_id not in farm_devices:
            return None, RejectionReason.UNKNOWN_DEVICE
        device = farm_devices[raw_device_id]

        # Rule 2: Timestamp must be valid ISO 8601 and contain explicit timezone info.
        try:
            ts_utc = parse_aware_iso8601_to_utc(raw_payload.get("ts"))
        except ValueError:
            return None, RejectionReason.INVALID_TIMESTAMP

        # Rule 3: Timestamp must not exceed server time by more than 5 minutes.
        if ts_utc > max_future_ts:
            return None, RejectionReason.FUTURE_TIMESTAMP

        # Rule 4: Reading value must be a finite number inside the device type's bounds.
        raw_value = raw_payload.get("value")
        # Explicitly exclude `bool` because `isinstance(True, int)` is True in Python.
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            return None, RejectionReason.OUT_OF_RANGE

        numeric_value = float(raw_value)
        if not math.isfinite(numeric_value):
            return None, RejectionReason.OUT_OF_RANGE

        min_val, max_val = VALUE_BOUNDS_BY_DEVICE_TYPE[DeviceType(device.type)]
        if numeric_value < min_val or numeric_value > max_val:
            return None, RejectionReason.OUT_OF_RANGE

        # Ensure `seq` is a valid non-negative integer matching the DB check constraint.
        raw_seq = raw_payload.get("seq")
        if isinstance(raw_seq, bool) or not isinstance(raw_seq, int) or raw_seq < 0:
            return None, RejectionReason.OUT_OF_RANGE

        return {
            "device_id": device.id,
            "seq": raw_seq,
            "ts": ts_utc,
            "value": numeric_value,
        }, None
