"""
Environment Defaults Bootstrap Module.

Layer: Bootstrap / Configuration Initialization.
Interacts with: `dotenv`, `os.environ`, and `app.bootstrap.env_validator`.

Responsibilities:
    - Load environment variables from a local `.env` file when present without
      overwriting variables already injected by Docker or the host shell.
    - Populate safe, non-secret default values for operational parameters.

Does NOT own:
    - Secret management or database credential generation (never hardcodes secrets).
    - Validation of required variables or enum constraints (handled by `env_validator`).
"""

import os
from pathlib import Path
from dotenv import load_dotenv


def apply_env_defaults(env_file: Path | str | None = None) -> None:
    """
    Load `.env` if available and apply safe non-secret defaults to `os.environ`.

    Why this is required:
        Following the reference backend's boot sequence, defaults must be applied
        deterministically before configuration validation and Pydantic settings
        instantiation so optional operational flags never cause startup failures.

    Parameters:
        env_file (Path | str | None): Optional explicit path to a `.env` file.
            When omitted, searches from the project root / current working directory.

    Returns:
        None

    Side Effects:
        Mutates `os.environ` by setting missing non-secret environment variables via
        `os.environ.setdefault`, preserving any values already supplied by the runtime.
    """
    # Load `.env` with override=False so container-injected environment variables
    # (e.g. from docker-compose.yml) always take precedence over local `.env` files.
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=False)
    else:
        load_dotenv(override=False)

    # Safe operational defaults only — NEVER place database credentials, API keys,
    # or cryptographic peppers in this mapping.
    safe_defaults: dict[str, str] = {
        "APP_ENV": "development",
        "APP_NAME": "airrigate-field-telemetry-api",
        "APP_HOST": "0.0.0.0",
        "APP_PORT": "8000",
        "LOG_LEVEL": "INFO",
        "CORS_ORIGINS": "*",
        "MAX_TELEMETRY_BATCH_SIZE": "500",
        "FUTURE_TIMESTAMP_SKEW_MINUTES": "5",
        "EXPECTED_DAILY_READINGS_PER_DEVICE": "96",
        "GAP_THRESHOLD_MINUTES": "30",
        "EVENT_MAX_INTERVAL_MINUTES": "15",
    }

    for key, default_value in safe_defaults.items():
        os.environ.setdefault(key, default_value)
