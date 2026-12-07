"""
Telemetry Ingestion & Concurrency Tests.

Covers:
    - Happy-path flow_meter and soil_moisture ingestion.
    - Exact 5-rule validation ordering (`unknown_device` -> `invalid_timestamp`
      -> `future_timestamp` -> `out_of_range` -> duplicate skip).
    - Cross-farm device isolation (`HO-ZA-FLOW` rejected under Green Acres key).
    - Naive timestamp rejection, invalid ISO 8601 rejection, and 5-min future skew.
    - Mixed batches preserving exact original index and storing `raw_payload`.
    - Out-of-order reading acceptance.
    - Batch ceiling enforcement (500 accepted, 501 -> HTTP 413).
    - Idempotent re-submission and concurrent duplicate protection.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.configs.database import get_db_session
from app.main import create_application
from app.models.reading_model import Reading
from app.models.rejection_model import Rejection

GREEN_ACRES_KEY = "ga-gw-7f3c91"
HILL_ORCHARD_KEY = "ho-gw-22b8e0"


def test_valid_readings_and_boundary_values(client: TestClient, db_session: Session) -> None:
    """
    Valid flow and moisture boundary values (0, 2000, 100) must be stored in UTC.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
        db_session (Session): Database session used to assert persisted row count.
    """
    payload = {
        "readings": [
            {
                "device_id": "GA-Z1-FLOW",
                "seq": 1,
                "ts": "2026-11-10T06:15:00+05:30",  # -> 2026-11-10T00:45:00Z
                "value": 0.0,
            },
            {
                "device_id": "GA-Z1-FLOW",
                "seq": 2,
                "ts": "2026-11-10T01:00:00Z",
                "value": 2000.0,
            },
            {
                "device_id": "GA-Z1-MOIST",
                "seq": 1,
                "ts": "2026-11-10T00:45:00Z",
                "value": 100.0,
            },
        ]
    }
    response = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json=payload,
    )
    assert response.status_code == 200
    assert response.json() == {"accepted": 3, "duplicates": 0, "rejected": []}

    stored_count = db_session.scalar(select(func.count()).select_from(Reading))
    assert stored_count == 3


def test_validation_rules_and_strict_precedence_order(
    client: TestClient,
    db_session: Session,
) -> None:
    """
    Verify all rejection reasons, strict Rule 1->4 precedence, and rejection audit persistence.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
        db_session (Session): Database session used to verify raw rejection rows.
    """
    now_utc = datetime.now(timezone.utc)
    within_skew_ts = (now_utc + timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
    too_far_future_ts = (now_utc + timedelta(minutes=6)).isoformat().replace("+00:00", "Z")

    batch = [
        # 0: Unknown device (even with invalid ts & bad value -> must fail Rule 1 first)
        {"device_id": "GA-Z3-FLOW", "seq": 1, "ts": "bad-ts", "value": -999},
        # 1: Device belonging to Hill Orchard sent with Green Acres key -> unknown_device
        {"device_id": "HO-ZA-FLOW", "seq": 1, "ts": "2026-11-10T00:00:00Z", "value": 10.0},
        # 2: Invalid timestamp (even with bad value -> must fail Rule 2 before Rule 4)
        {"device_id": "GA-Z1-FLOW", "seq": 10, "ts": "2026-11-11 25:00", "value": -50},
        # 3: Naive timestamp (no tz) -> invalid_timestamp
        {"device_id": "GA-Z1-FLOW", "seq": 11, "ts": "2026-11-10T00:45:00", "value": 5.0},
        # 4: Future timestamp (> 5 min ahead) -> future_timestamp
        {"device_id": "GA-Z1-MOIST", "seq": 12, "ts": too_far_future_ts, "value": 45.0},
        # 5: Out-of-range flow (< 0 and > 2000) -> out_of_range
        {"device_id": "GA-Z2-FLOW", "seq": 13, "ts": "2026-11-10T00:00:00Z", "value": -5.0},
        {"device_id": "GA-Z2-FLOW", "seq": 14, "ts": "2026-11-10T00:15:00Z", "value": 2000.1},
        # 6: Out-of-range moisture (> 100 and boolean) -> out_of_range
        {"device_id": "GA-Z1-MOIST", "seq": 15, "ts": "2026-11-10T00:00:00Z", "value": 134.0},
        {"device_id": "GA-Z1-MOIST", "seq": 16, "ts": "2026-11-10T00:15:00Z", "value": True},
        # 7: Valid reading within +5 min skew -> accepted
        {"device_id": "GA-Z1-FLOW", "seq": 17, "ts": within_skew_ts, "value": 12.5},
        # 8: Out-of-order earlier valid reading -> accepted
        {"device_id": "GA-Z1-FLOW", "seq": 18, "ts": "2026-11-09T18:30:00Z", "value": 0.0},
    ]

    response = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json={"readings": batch},
    )
    assert response.status_code == 200
    body = response.json()

    assert body["accepted"] == 2
    assert body["duplicates"] == 0
    assert body["rejected"] == [
        {"index": 0, "reason": "unknown_device"},
        {"index": 1, "reason": "unknown_device"},
        {"index": 2, "reason": "invalid_timestamp"},
        {"index": 3, "reason": "invalid_timestamp"},
        {"index": 4, "reason": "future_timestamp"},
        {"index": 5, "reason": "out_of_range"},
        {"index": 6, "reason": "out_of_range"},
        {"index": 7, "reason": "out_of_range"},
        {"index": 8, "reason": "out_of_range"},
    ]

    # Verify all 9 rejections were persisted with unmodified raw payloads.
    rejections = list(
        db_session.scalars(select(Rejection).order_by(Rejection.id.asc())).all()
    )
    assert len(rejections) == 9
    assert rejections[0].raw_payload == batch[0]
    assert rejections[2].raw_payload == batch[2]


def test_duplicate_detection_intra_batch_and_repeat_submission(client: TestClient) -> None:
    """
    Duplicate `(device_id, seq)` must be skipped within and across batch submissions.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    payload = {
        "readings": [
            {"device_id": "GA-Z1-FLOW", "seq": 100, "ts": "2026-11-10T00:00:00Z", "value": 10.0},
            {"device_id": "GA-Z1-FLOW", "seq": 100, "ts": "2026-11-10T00:00:00Z", "value": 10.0},
            {"device_id": "GA-Z1-FLOW", "seq": 101, "ts": "2026-11-10T00:15:00Z", "value": 20.0},
        ]
    }
    first = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json=payload,
    )
    assert first.status_code == 200
    assert first.json() == {"accepted": 2, "duplicates": 1, "rejected": []}

    # Re-sending the exact same batch must accept 0 and count all 3 as duplicates.
    second = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json=payload,
    )
    assert second.status_code == 200
    assert second.json() == {"accepted": 0, "duplicates": 3, "rejected": []}


def test_batch_size_limit_500_vs_501(client: TestClient) -> None:
    """
    Batch of 500 readings succeeds; batch of 501 readings returns HTTP 413.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    base_ts = datetime(2026, 11, 10, 0, 0, tzinfo=timezone.utc)
    readings_500 = [
        {
            "device_id": "GA-Z1-FLOW",
            "seq": i,
            "ts": (base_ts + timedelta(minutes=15 * i)).isoformat().replace("+00:00", "Z"),
            "value": 1.0,
        }
        for i in range(500)
    ]
    res_ok = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json={"readings": readings_500},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["accepted"] == 500

    readings_501 = readings_500 + [
        {
            "device_id": "GA-Z1-FLOW",
            "seq": 500,
            "ts": "2026-11-20T00:00:00Z",
            "value": 1.0,
        }
    ]
    res_too_large = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json={"readings": readings_501},
    )
    assert res_too_large.status_code == 413
    assert res_too_large.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_concurrent_identical_batches_prevent_duplicates(
    db_session_factory: sessionmaker[Session],
    seeded_session: Session,  # noqa: ARG001
) -> None:
    """
    Simultaneous requests containing identical readings must never create duplicates
    or fail with IntegrityError 500s.

    Parameters:
        db_session_factory (sessionmaker[Session]): Shared session factory across threads.
        seeded_session (Session): Fixture ensuring seed data is committed beforehand.
    """
    app = create_application()

    def _override_db() -> object:
        """Yield an independent database session per concurrent worker thread."""
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db

    batch = {
        "readings": [
            {
                "device_id": "GA-Z1-FLOW",
                "seq": seq,
                "ts": (datetime(2026, 11, 10, 0, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * seq))
                .isoformat()
                .replace("+00:00", "Z"),
                "value": float(seq),
            }
            for seq in range(1, 21)
        ]
    }

    def _submit() -> dict[str, object]:
        """Post the shared 20-reading batch from an isolated TestClient worker."""
        with TestClient(app) as worker_client:
            res = worker_client.post(
                "/telemetry",
                headers={"X-Gateway-Key": GREEN_ACRES_KEY},
                json=batch,
            )
            assert res.status_code == 200
            return res.json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _submit(), range(4)))

    app.dependency_overrides.clear()

    total_accepted = sum(int(r["accepted"]) for r in results)  # type: ignore[arg-type]
    total_duplicates = sum(int(r["duplicates"]) for r in results)  # type: ignore[arg-type]

    assert total_accepted == 20
    assert total_duplicates == 60

    with db_session_factory() as verify_session:
        count = verify_session.scalar(select(func.count()).select_from(Reading))
        assert count == 20
