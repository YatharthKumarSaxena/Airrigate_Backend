"""
Environment Validator Bootstrap Module.

Layer: Bootstrap / Configuration Validation.
Interacts with: `os.environ`, `app.configs.constants`, and `app.main` / CLI scripts.

Responsibilities:
    - Perform fail-fast validation of mandatory environment variables before
      constructing database engines or accepting HTTP traffic.
    - Validate enumerated operational settings (`APP_ENV`, `LOG_LEVEL`) and
      numeric configuration bounds.

Does NOT own:
    - Applying default values (handled beforehand by `env_defaults.apply_env_defaults`).
    - Typed settings object creation (handled afterwards by `app.configs.settings`).
"""

import os
from app.configs.constants import ALLOWED_APP_ENVS, ALLOWED_LOG_LEVELS


class EnvironmentConfigurationError(RuntimeError):
    """
    Raised when mandatory environment variables are missing or invalid at startup.

    Why this exists:
        Using a dedicated exception allows CLI scripts, tests, and the ASGI
        lifespan hook to catch and report configuration errors cleanly rather
        than calling `sys.exit` directly inside library code.
    """


def require_env_vars(keys: list[str], context: str = "Application Boot") -> None:
    """
    Verify that every specified environment variable is present and non-empty.

    Why this is required:
        Catching missing database URLs or secrets during startup prevents opaque
        runtime errors on the first incoming telemetry request.

    Parameters:
        keys (list[str]): Environment variable names that must be set and non-blank.
        context (str): Human-readable boot stage label included in error diagnostics.

    Returns:
        None

    Raises:
        EnvironmentConfigurationError: If one or more required variables are missing
            or contain only whitespace.
    """
    missing: list[str] = [
        key for key in keys if os.environ.get(key) is None or os.environ.get(key, "").strip() == ""
    ]

    if missing:
        raise EnvironmentConfigurationError(
            f"[{context}] Missing required environment variables: {', '.join(missing)}"
        )


def validate_environment() -> None:
    """
    Execute complete startup environment validation after defaults are applied.

    Why this is required:
        Guarantees that infrastructure credentials (`DATABASE_URL`), cryptographic
        configuration (`GATEWAY_KEY_PEPPER`), and operational enums are valid
        before the application initializes database pools or routers.

    Parameters:
        None

    Returns:
        None

    Raises:
        EnvironmentConfigurationError: When required variables are absent, enum
            values are unrecognized, or numeric bounds are non-positive.
    """
    # Core required infrastructure and security variables.
    require_env_vars(
        keys=["DATABASE_URL", "GATEWAY_KEY_PEPPER"],
        context="Core Infrastructure",
    )

    app_env = os.environ.get("APP_ENV", "").strip().lower()
    if app_env not in ALLOWED_APP_ENVS:
        raise EnvironmentConfigurationError(
            f"Invalid APP_ENV='{app_env}'. Allowed values: {', '.join(sorted(ALLOWED_APP_ENVS))}"
        )

    log_level = os.environ.get("LOG_LEVEL", "").strip().upper()
    if log_level not in ALLOWED_LOG_LEVELS:
        raise EnvironmentConfigurationError(
            f"Invalid LOG_LEVEL='{log_level}'. Allowed values: {', '.join(sorted(ALLOWED_LOG_LEVELS))}"
        )

    # Validate positive integer settings early so invalid values fail at boot.
    positive_int_keys = [
        "APP_PORT",
        "MAX_TELEMETRY_BATCH_SIZE",
        "FUTURE_TIMESTAMP_SKEW_MINUTES",
        "EXPECTED_DAILY_READINGS_PER_DEVICE",
        "GAP_THRESHOLD_MINUTES",
        "EVENT_MAX_INTERVAL_MINUTES",
    ]
    for key in positive_int_keys:
        raw_val = os.environ.get(key, "")
        try:
            parsed = int(raw_val)
        except ValueError as exc:
            raise EnvironmentConfigurationError(
                f"Environment variable {key} must be an integer, got '{raw_val}'"
            ) from exc
        if parsed <= 0:
            raise EnvironmentConfigurationError(
                f"Environment variable {key} must be positive, got {parsed}"
            )
