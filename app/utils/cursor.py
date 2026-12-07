"""
Cursor Pagination Token Utility Module.

Layer: Utility / Pagination.
Interacts with: `ReadingController`, `ReadingService`, and `ReadingRepository`.

Responsibilities:
    - Encode and decode opaque URL-safe Base64 cursors representing the composite
      sort key `(ts, id)` used by keyset pagination on `GET /devices/{id}/readings`.

Does NOT own:
    - Database keyset filtering (`(ts, id) > (cursor_ts, cursor_id)`), which is
      owned by `ReadingRepository`.
"""

import base64
import json
from datetime import datetime

from app.utils.datetime_utils import format_utc_iso, parse_aware_iso8601_to_utc
from app.utils.exceptions import ValidationError


def encode_reading_cursor(ts: datetime, reading_id: int) -> str:
    """
    Encode the last returned reading's `(ts, id)` sort key into an opaque cursor.

    Why `(ts, id)`:
        Sorting solely by `ts` is non-deterministic if two readings ever share a
        timestamp. Pairing `ts` with the monotonic primary key `id` guarantees a
        strict total ordering with zero skipped or duplicated items across pages.

    Parameters:
        ts (datetime): UTC-aware timestamp of the last item on the current page.
        reading_id (int): Primary key ID of the last item on the current page.

    Returns:
        str: URL-safe Base64 string representing the cursor position.
    """
    payload = {"ts": format_utc_iso(ts), "id": reading_id}
    raw_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii")


def decode_reading_cursor(cursor: str) -> tuple[datetime, int]:
    """
    Decode and validate an opaque pagination cursor into `(ts_utc, reading_id)`.

    Parameters:
        cursor (str): Opaque cursor token received via the `?cursor=` query param.

    Returns:
        tuple[datetime, int]: `(cursor_ts_utc, cursor_reading_id)` for keyset filtering.

    Raises:
        ValidationError: If the cursor cannot be Base64/JSON-decoded or contains
            an invalid timestamp or non-integer `id`.
    """
    try:
        # Pad Base64 length if clients strip trailing '=' characters.
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(decoded_bytes.decode("utf-8"))
        if not isinstance(data, dict) or "ts" not in data or "id" not in data:
            raise ValueError("Missing cursor keys.")

        cursor_ts = parse_aware_iso8601_to_utc(data["ts"])
        raw_id = data["id"]
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id < 0:
            raise ValueError("Cursor id must be a non-negative integer.")

        return cursor_ts, raw_id
    except Exception as exc:
        raise ValidationError(
            message="Invalid pagination cursor.",
            details={"cursor": "Malformed or expired cursor token."},
        ) from exc
