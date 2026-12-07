"""
Idempotent Database Seed Script Module.

Layer: CLI / Operational Script.
Interacts with: `app.bootstrap`, `app.configs.database`, `app.configs.settings`,
    and `app.services.bootstrap.seed_service`.

Usage:
    python -m scripts.seed
    python -m scripts.seed --file data/seed.json

Responsibilities:
    - Bootstrap environment configuration and logging.
    - Invoke `SeedService` to idempotently populate farms, zones, and devices
      from `data/seed.json` without storing plaintext gateway keys.
"""

import argparse
import logging
from pathlib import Path

from app.bootstrap.env_defaults import apply_env_defaults
from app.bootstrap.env_validator import validate_environment
from app.configs.database import get_session_factory
from app.configs.settings import get_settings
from app.services.bootstrap.seed_service import SeedService
from app.utils.logger import configure_logging

DEFAULT_SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "seed.json"


def run_seed(seed_path: Path) -> None:
    """
    Bootstrap settings, open a DB session, and execute idempotent seeding.

    Parameters:
        seed_path (Path): Path to the JSON seed file.

    Returns:
        None
    """
    apply_env_defaults()
    validate_environment()
    settings = get_settings()
    configure_logging(settings.log_level)

    logger = logging.getLogger("airrigate.seed")
    session_factory = get_session_factory()

    with session_factory() as session:
        service = SeedService(
            session=session,
            gateway_key_pepper=settings.gateway_key_pepper,
        )
        summary = service.seed_from_file(seed_path)

    logger.info(
        "Database seed completed successfully",
        extra={
            "fields": {
                "seed_file": str(seed_path),
                "farms_processed": summary.farms_processed,
                "zones_processed": summary.zones_processed,
                "devices_processed": summary.devices_processed,
            }
        },
    )
    print(
        f"Seeded successfully: {summary.farms_processed} farms, "
        f"{summary.zones_processed} zones, {summary.devices_processed} devices."
    )


def main() -> None:
    """CLI entrypoint parsing `--file` argument and executing `run_seed`."""
    parser = argparse.ArgumentParser(description="Idempotently seed Airrigate database.")
    parser.add_argument(
        "--file",
        type=Path,
        default=DEFAULT_SEED_FILE,
        help="Path to seed.json (default: data/seed.json)",
    )
    args = parser.parse_args()
    run_seed(args.file)


if __name__ == "__main__":
    main()
