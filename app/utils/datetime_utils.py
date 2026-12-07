"""
Timezone & ISO 8601 DateTime Utility Module.

Layer: Utility / Time-Series Correctness.
Interacts with: Ingestion validation, Analytics services, Pagination cursors,
    and Response serialization.

Responsibilities:
    - Strictly parse ISO 8601 timestamps that include explicit timezone info.
    - Reject naive timestamps (never implicitly assume UTC).
    - Normalize parsed timestamps to UTC (`datetime.timezone.utc`).
    - Convert UTC timestamps to a farm's IANA timezone (`zoneinfo.ZoneInfo`)
      exclusively for local calendar-day grouping and local date boundary queries.
    - Format UTC timestamps consistently as ISO 8601 strings (`Z` suffix).

Does NOT own:
    - Future-timestamp skew policy thresholds (owned by `Settings` / ingestion service).
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def parse_aware_iso8601_to_utc(raw_value: object) -> datetime:
    """
    Parse an ISO 8601 datetime string with an explicit timezone and normalize to UTC.

    Why this is strict:
        The assignment mandates that naive timestamps (without `Z` or `±HH:MM`)
        must NEVER be silently treated as UTC. Date-only strings (e.g. "2026-11-10")
        are also rejected because they lack time and timezone components.

    Parameters:
        raw_value (object): Candidate timestamp value from a telemetry reading
            or query parameter.

    Returns:
        datetime: Timezone-aware `datetime` normalized to `timezone.utc`.

    Raises:
        ValueError: If `raw_value` is not a string, is not valid ISO 8601,
            lacks a time component, or has no timezone offset.
    """
    if not isinstance(raw_value, str):
        raise ValueError("Timestamp must be an ISO 8601 string.")

    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError("Timestamp cannot be blank.")

    # Require a time separator ('T', 't', or space) so date-only strings like
    # "2026-11-10" are rejected even though Python's date.fromisoformat exists.
    if "T" not in cleaned and "t" not in cleaned and " " not in cleaned:
        raise ValueError("Timestamp must include both date and time components.")

    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO 8601 timestamp: {cleaned}") from exc

    # Reject naive datetimes (tzinfo is None or utcoffset is None).
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Timestamp must include an explicit timezone offset or 'Z'.")

    return parsed.astimezone(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """
    Normalize an already-parsed `datetime` to `timezone.utc`, rejecting naive instances.

    Parameters:
        dt (datetime): Datetime object to validate and normalize.

    Returns:
        datetime: UTC-normalized `datetime`.

    Raises:
        ValueError: If `dt` is timezone-naive.
    """
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware.")
    return dt.astimezone(timezone.utc)


def format_utc_iso(dt: datetime) -> str:
    """
    Serialize a timezone-aware `datetime` as a UTC ISO 8601 string with `Z` suffix.

    Parameters:
        dt (datetime): Timezone-aware datetime to format.

    Returns:
        str: ISO 8601 UTC timestamp string (e.g., `"2026-11-10T00:45:00Z"`).
    """
    utc_dt = ensure_utc(dt)
    return utc_dt.isoformat().replace("+00:00", "Z")


def get_zone_info(iana_name: str) -> ZoneInfo:
    """
    Resolve an IANA timezone name into a `ZoneInfo` instance.

    Parameters:
        iana_name (str): IANA timezone string (e.g., `"Asia/Kolkata"`).

    Returns:
        ZoneInfo: Standard library timezone object.

    Raises:
        ValueError: If the IANA timezone identifier is invalid or unknown.
    """
    try:
        return ZoneInfo(iana_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA timezone: {iana_name}") from exc


def local_date_bounds_to_utc(
    from_date: date,
    to_date: date,
    farm_tz: ZoneInfo,
) -> tuple[datetime, datetime]:
    """
    Convert an inclusive farm-local date range `[from_date, to_date]` into a
    half-open UTC datetime interval `[start_utc, end_utc_exclusive)`.

    Why half-open `[start, end_exclusive)`:
        Computing midnight of `from_date` and midnight of `to_date + 1 day` in
        the farm's local timezone and converting both endpoints to UTC avoids
        off-by-one errors around `23:59:59.999999` and handles DST transitions cleanly.

    Parameters:
        from_date (date): Inclusive local start date.
        to_date (date): Inclusive local end date.
        farm_tz (ZoneInfo): Farm's IANA timezone.

    Returns:
        tuple[datetime, datetime]: `(start_utc_inclusive, end_utc_exclusive)`.
    """
    start_local = datetime.combine(from_date, time.min, tzinfo=farm_tz)
    end_local_exclusive = datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=farm_tz)
    return start_local.astimezone(timezone.utc), end_local_exclusive.astimezone(timezone.utc)
