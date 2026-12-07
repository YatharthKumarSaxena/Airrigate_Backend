"""
Typed Application Settings Module.

Layer: Configuration.
Interacts with: `app.bootstrap`, `app.configs.database`, `app.main`, Services,
    Middleware, and CLI scripts.

Responsibilities:
    - Provide strongly typed, validated runtime configuration via Pydantic
      `BaseSettings`.
    - Expose `get_settings()` for dependency injection and module configuration.

Does NOT own:
    - Loading raw `.env` files or mutating `os.environ` (done in `app.bootstrap`).
"""

from functools import lru_cache
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Strongly typed application configuration loaded from validated environment variables.

    Every attribute maps directly to an environment variable documented in `.env.example`.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = Field(default="development", description="Deployment environment name.")
    app_name: str = Field(default="airrigate-field-telemetry-api", description="Service identifier.")
    app_host: str = Field(default="0.0.0.0", description="Bind host for Uvicorn.")
    app_port: int = Field(default=8000, ge=1, le=65535, description="Bind port for Uvicorn.")
    log_level: str = Field(default="INFO", description="Root structured logger level.")
    cors_origins: str = Field(default="*", description="Comma-separated list of allowed CORS origins.")

    database_url: str = Field(..., description="SQLAlchemy PostgreSQL connection URI.")
    gateway_key_pepper: str = Field(..., min_length=8, description="Secret pepper for HMAC-SHA256 key hashing.")

    max_telemetry_batch_size: int = Field(default=500, ge=1, description="Max readings allowed per POST /telemetry.")
    future_timestamp_skew_minutes: int = Field(default=5, ge=0, description="Allowed clock skew ahead of server UTC.")
    expected_daily_readings_per_device: int = Field(
        default=96, ge=1, description="Denominator for daily completeness (15-min intervals)."
    )
    gap_threshold_minutes: int = Field(
        default=30, ge=1, description="Minimum interval between consecutive readings to classify as a gap."
    )
    event_max_interval_minutes: int = Field(
        default=15, ge=1, description="Maximum interval between consecutive positive flow readings in one event."
    )

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        """
        Normalize log level strings to uppercase for Python's `logging` module.

        Parameters:
            value (str): Raw log level string from environment configuration
                (e.g., `"info"`, `"DEBUG"`).

        Returns:
            str: Trimmed uppercase log level name accepted by `logging.setLevel`.
        """
        return value.strip().upper()

    @property
    def cors_origin_list(self) -> list[str]:
        """
        Parse `cors_origins` into a list suitable for Starlette `CORSMiddleware`.

        Returns:
            list[str]: Trimmed origin strings, defaulting to `["*"]` if empty.
        """
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        return origins or ["*"]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Return the cached `Settings` singleton.

    Why cached:
        Avoids re-parsing environment variables on every injected FastAPI request
        while allowing tests to call `get_settings.cache_clear()` when overriding env vars.

    Returns:
        Settings: Validated application settings instance.
    """
    return Settings()
