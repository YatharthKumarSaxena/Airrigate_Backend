"""
Reading & Rejection Query Service Module.

Layer: Domain Service (Query / Pagination).
Interacts with: `ReadingRepositoryProtocol`, `RejectionRepositoryProtocol`,
    and `app.utils.cursor`.

Responsibilities:
    - Execute deterministic `(ts, id)` cursor-based pagination for device readings.
    - Query and return farm rejection audit logs with optional `reason` filtering.
"""

from datetime import datetime

from app.repositories.interfaces.base_interfaces import (
    ReadingRepositoryProtocol,
    RejectionRepositoryProtocol,
)
from app.schemas.device_schema import PaginatedReadingsResponse, ReadingItemResponse
from app.schemas.telemetry_schema import FarmRejectionsResponse, RejectionRecordResponse
from app.utils.cursor import decode_reading_cursor, encode_reading_cursor


class ReadingQueryService:
    """
    Service handling paginated reading retrieval and farm rejection queries.
    """

    def __init__(
        self,
        reading_repo: ReadingRepositoryProtocol,
        rejection_repo: RejectionRepositoryProtocol,
    ) -> None:
        """
        Parameters:
            reading_repo (ReadingRepositoryProtocol): Repository for `readings` access.
            rejection_repo (RejectionRepositoryProtocol): Repository for `rejections` access.
        """
        self._reading_repo = reading_repo
        self._rejection_repo = rejection_repo

    def get_device_readings(
        self,
        device_id: str,
        from_ts: datetime | None,
        to_ts: datetime | None,
        cursor: str | None,
        limit: int,
    ) -> PaginatedReadingsResponse:
        """
        Retrieve a cursor-paginated page of readings for `device_id` sorted by `(ts, id)`.

        Parameters:
            device_id (str): Verified device identifier.
            from_ts (datetime | None): Optional inclusive lower UTC bound.
            to_ts (datetime | None): Optional inclusive upper UTC bound.
            cursor (str | None): Opaque Base64 `(ts, id)` cursor from previous page.
            limit (int): Maximum number of readings to return on this page.

        Returns:
            PaginatedReadingsResponse: Items for the current page, `next_cursor`,
                and `has_more` indicator.
        """
        cursor_ts: datetime | None = None
        cursor_id: int | None = None
        if cursor is not None:
            cursor_ts, cursor_id = decode_reading_cursor(cursor)

        # Repository fetches `limit + 1` rows so we can determine `has_more`
        # without executing a separate COUNT(*) query.
        fetched = self._reading_repo.list_by_device_cursor(
            device_id=device_id,
            from_ts=from_ts,
            to_ts=to_ts,
            cursor_ts=cursor_ts,
            cursor_id=cursor_id,
            limit=limit,
        )

        has_more = len(fetched) > limit
        page_rows = fetched[:limit]

        next_cursor: str | None = None
        if has_more and page_rows:
            last_row = page_rows[-1]
            next_cursor = encode_reading_cursor(ts=last_row.ts, reading_id=last_row.id)

        items = [
            ReadingItemResponse(
                id=row.id,
                device_id=row.device_id,
                seq=row.seq,
                ts=row.ts,
                value=row.value,
            )
            for row in page_rows
        ]

        return PaginatedReadingsResponse(
            device_id=device_id,
            items=items,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    def get_farm_rejections(
        self,
        farm_id: int,
        reason: str | None,
        limit: int,
    ) -> FarmRejectionsResponse:
        """
        Retrieve stored telemetry rejections for a farm, optionally filtered by reason.

        Parameters:
            farm_id (int): Verified farm primary key.
            reason (str | None): Optional canonical rejection reason filter.
            limit (int): Maximum number of rejection records to return.

        Returns:
            FarmRejectionsResponse: Matching rejection audit entries.
        """
        rows = self._rejection_repo.list_by_farm(
            farm_id=farm_id,
            reason=reason,
            limit=limit,
        )
        items = [
            RejectionRecordResponse(
                id=row.id,
                farm_id=row.farm_id,
                received_at=row.received_at,
                reason=row.reason,
                raw_payload=row.raw_payload,
            )
            for row in rows
        ]
        return FarmRejectionsResponse(
            farm_id=farm_id,
            count=len(items),
            items=items,
        )
