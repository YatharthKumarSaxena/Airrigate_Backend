"""
Telemetry Replay Script Module.

Layer: CLI / Operational Script.
Interacts with: Running Airrigate API (`POST /telemetry`), `data/telemetry.jsonl`,
    and `data/seed.json` (used to resolve Green Acres' gateway key without
    hardcoding credentials inside application source code).

Usage:
    python -m scripts.replay
    python -m scripts.replay --api-url http://localhost:8000 --batch-size 100

Responsibilities:
    - Stream records from `data/telemetry.jsonl` in batches of 100.
    - Authenticate with `X-Gateway-Key`.
    - Print per-batch ingestion results and aggregate final totals
      (accepted, duplicates, and rejections broken down by reason).
"""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TELEMETRY_FILE = PROJECT_ROOT / "data" / "telemetry.jsonl"
DEFAULT_SEED_FILE = PROJECT_ROOT / "data" / "seed.json"
DEFAULT_FARM_NAME = "Green Acres"


def resolve_gateway_key(
    cli_key: str | None,
    seed_file: Path,
    farm_name: str = DEFAULT_FARM_NAME,
) -> str:
    """
    Resolve the farm gateway key from CLI flag, `GATEWAY_KEY` env var, or `seed.json`.

    Why resolved dynamically rather than hardcoded:
        Keeps secrets out of application source code while allowing `scripts/replay.py`
        to run zero-config against the sample dataset.

    Parameters:
        cli_key (str | None): Explicit `--gateway-key` CLI override.
        seed_file (Path): Path to `seed.json` containing sample farm credentials.
        farm_name (str): Target farm name to look up in `seed.json`.

    Returns:
        str: Plaintext gateway key for the `X-Gateway-Key` header.

    Raises:
        RuntimeError: If no key can be located from CLI, env, or `seed.json`.
    """
    if cli_key and cli_key.strip():
        return cli_key.strip()

    env_key = os.environ.get("GATEWAY_KEY", "").strip()
    if env_key:
        return env_key

    if seed_file.exists():
        seed_data = json.loads(seed_file.read_text(encoding="utf-8"))
        for farm in seed_data.get("farms", []):
            if farm.get("name") == farm_name and farm.get("gateway_key"):
                return str(farm["gateway_key"])

    raise RuntimeError(
        f"Could not resolve gateway key for '{farm_name}'. "
        "Provide --gateway-key, set GATEWAY_KEY, or ensure data/seed.json exists."
    )


def load_jsonl_readings(telemetry_path: Path) -> list[dict[str, Any]]:
    """
    Load JSONL telemetry records from disk preserving original line order.

    Parameters:
        telemetry_path (Path): Path to `telemetry.jsonl`.

    Returns:
        list[dict[str, Any]]: Parsed raw reading dictionaries.
    """
    if not telemetry_path.exists():
        raise FileNotFoundError(f"Telemetry file not found: {telemetry_path}")

    readings: list[dict[str, Any]] = []
    with telemetry_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                readings.append(json.loads(stripped))
    return readings


def run_replay(
    api_url: str,
    telemetry_file: Path,
    gateway_key: str,
    batch_size: int = 100,
) -> dict[str, Any]:
    """
    Replay `telemetry.jsonl` to `POST {api_url}/telemetry` in fixed-size batches.

    Parameters:
        api_url (str): Base URL of the running Airrigate API (e.g., `http://localhost:8000`).
        telemetry_file (Path): Path to the JSONL readings file.
        gateway_key (str): Gateway secret sent in `X-Gateway-Key`.
        batch_size (int): Number of readings per HTTP POST request (default 100).

    Returns:
        dict[str, Any]: Aggregate totals (`total_sent`, `accepted`, `duplicates`,
            `rejected_total`, `rejections_by_reason`).

    Raises:
        httpx.HTTPStatusError: If the API returns a non-2xx status code.
    """
    readings = load_jsonl_readings(telemetry_file)
    endpoint = f"{api_url.rstrip('/')}/telemetry"
    headers = {"X-Gateway-Key": gateway_key}

    total_accepted = 0
    total_duplicates = 0
    rejection_counts: Counter[str] = Counter()

    with httpx.Client(timeout=30.0) as client:
        for batch_num, offset in enumerate(range(0, len(readings), batch_size), start=1):
            batch = readings[offset : offset + batch_size]
            response = client.post(
                endpoint,
                json={"readings": batch},
                headers=headers,
            )
            response.raise_for_status()
            body = response.json()

            accepted = int(body["accepted"])
            duplicates = int(body["duplicates"])
            rejected = body["rejected"]

            total_accepted += accepted
            total_duplicates += duplicates
            for item in rejected:
                rejection_counts[item["reason"]] += 1

            print(
                f"Batch {batch_num:02d} ({len(batch):3d} readings): "
                f"accepted={accepted}, duplicates={duplicates}, rejected={len(rejected)}"
            )

    summary = {
        "total_sent": len(readings),
        "accepted": total_accepted,
        "duplicates": total_duplicates,
        "rejected_total": sum(rejection_counts.values()),
        "rejections_by_reason": dict(sorted(rejection_counts.items())),
    }

    print("\n=== Replay Final Totals ===")
    print(f"Total Sent : {summary['total_sent']}")
    print(f"Accepted   : {summary['accepted']}")
    print(f"Duplicates : {summary['duplicates']}")
    print(f"Rejected   : {summary['rejected_total']}")
    for reason, count in summary["rejections_by_reason"].items():
        print(f"  - {reason}: {count}")

    return summary


def main() -> None:
    """CLI entrypoint parsing replay flags and executing `run_replay`."""
    parser = argparse.ArgumentParser(description="Replay telemetry.jsonl to Airrigate API.")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("API_BASE_URL", "http://localhost:8000"),
        help="Base URL of Airrigate API (default: API_BASE_URL or http://localhost:8000)",
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=DEFAULT_TELEMETRY_FILE,
        help="Path to telemetry.jsonl (default: data/telemetry.jsonl)",
    )
    parser.add_argument(
        "--seed-file",
        type=Path,
        default=DEFAULT_SEED_FILE,
        help="Path to seed.json used to resolve Green Acres gateway key",
    )
    parser.add_argument(
        "--gateway-key",
        default=None,
        help="Optional explicit X-Gateway-Key override",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Number of readings per POST /telemetry batch (default: 100)",
    )
    args = parser.parse_args()

    gateway_key = resolve_gateway_key(
        cli_key=args.gateway_key,
        seed_file=args.seed_file,
    )
    run_replay(
        api_url=args.api_url,
        telemetry_file=args.file,
        gateway_key=gateway_key,
        batch_size=args.batch_size,
    )


if __name__ == "__main__":
    main()
