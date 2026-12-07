"""
Domain and Application Constants Module.

Layer: Configuration.
Interacts with: Models, Validators, Services, Middleware, and Bootstrap modules.

Responsibilities:
    - Centralize immutable domain enumerations, validation thresholds, HTTP
      header names, and canonical rejection/error reason codes.

Does NOT own:
    - Environment-dependent runtime settings (handled by `app.configs.settings`).
"""

from enum import StrEnum


class DeviceType(StrEnum):
    """
    Supported sensor device categories deployed across farm zones.

    Each device type governs valid measurement ranges during telemetry ingestion
    and determines whether readings contribute to water usage or soil moisture.
    """

    FLOW_METER = "flow_meter"
    SOIL_MOISTURE = "soil_moisture"


class RejectionReason(StrEnum):
    """
    Canonical rejection reason codes persisted in the `rejections` table and
    returned in `POST /telemetry` batch responses.

    Ordered identically to the specification's 5-step validation pipeline.
    """

    UNKNOWN_DEVICE = "unknown_device"
    INVALID_TIMESTAMP = "invalid_timestamp"
    FUTURE_TIMESTAMP = "future_timestamp"
    OUT_OF_RANGE = "out_of_range"


class ErrorCode(StrEnum):
    """
    Standardized machine-readable error codes for centralized JSON error responses.
    """

    UNAUTHORIZED = "UNAUTHORIZED"
    NOT_FOUND = "NOT_FOUND"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    BAD_REQUEST = "BAD_REQUEST"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# Valid sensor value bounds (inclusive) keyed by DeviceType.
# Defining bounds in a uniform lookup table avoids scattered if/elif range checks.
VALUE_BOUNDS_BY_DEVICE_TYPE: dict[DeviceType, tuple[float, float]] = {
    DeviceType.FLOW_METER: (0.0, 2000.0),
    DeviceType.SOIL_MOISTURE: (0.0, 100.0),
}

# Canonical HTTP headers used across authentication and request correlation.
GATEWAY_KEY_HEADER = "X-Gateway-Key"
REQUEST_ID_HEADER = "X-Request-ID"

# Allowed bootstrap environment enums.
ALLOWED_APP_ENVS: frozenset[str] = frozenset({"development", "testing", "staging", "production"})
ALLOWED_LOG_LEVELS: frozenset[str] = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
