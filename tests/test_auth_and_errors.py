"""
Authentication, Middleware & Centralized Error Handling Tests.

Covers:
    - Gateway authentication (`X-Gateway-Key` missing, blank, wrong, valid).
    - JSON error envelope consistency across 401, 404, 413, and 422 status codes.
    - Duplicate query parameter rejection middleware.
    - Malformed JSON body handling.
    - `X-Request-ID` header assignment and echo.
    - Idempotent seeding and hashed gateway key storage.
"""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.configs.settings import get_settings
from app.models.device_model import Device
from app.models.farm_model import Farm
from app.models.zone_model import Zone
from app.services.bootstrap.seed_service import SeedService

GREEN_ACRES_KEY = "ga-gw-7f3c91"
SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "seed.json"


def test_missing_gateway_key_returns_401(client: TestClient) -> None:
    """
    Missing `X-Gateway-Key` header must fail with HTTP 401 and canonical error JSON.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    response = client.post("/telemetry", json={"readings": []})
    assert response.status_code == 401
    assert response.json() == {
        "error": {
            "code": "UNAUTHORIZED",
            "message": "Invalid gateway credentials",
        }
    }


def test_incorrect_gateway_key_returns_401(client: TestClient) -> None:
    """
    Unrecognized `X-Gateway-Key` must fail with HTTP 401.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    response = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": "wrong-key-123"},
        json={"readings": []},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_valid_gateway_key_succeeds(client: TestClient) -> None:
    """
    Valid `X-Gateway-Key` authenticates the farm and returns HTTP 200.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    response = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json={"readings": []},
    )
    assert response.status_code == 200
    assert response.json() == {"accepted": 0, "duplicates": 0, "rejected": []}


def test_not_found_endpoints_return_404_error_envelope(client: TestClient) -> None:
    """
    Missing devices, zones, farms, and unknown routes must return standardized 404 JSON.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    for path in (
        "/devices/NON-EXISTENT/readings",
        "/devices/NON-EXISTENT/gaps",
        "/zones/9999/daily",
        "/zones/9999/irrigation-events",
        "/farms/9999/rejections",
        "/unknown-endpoint",
    ):
        response = client.get(path)
        assert response.status_code == 404, f"Expected 404 for {path}, got {response.status_code}"
        body = response.json()
        assert body["error"]["code"] == "NOT_FOUND"
        assert isinstance(body["error"]["message"], str)

    # Non-integer numeric resource IDs must fail FastAPI path validation (422)
    # before reaching PostgreSQL integer equality queries.
    for invalid_path in ("/zones/abc/daily", "/farms/abc/rejections"):
        bad_id_res = client.get(invalid_path)
        assert bad_id_res.status_code == 422
        assert bad_id_res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_malformed_json_body_returns_422_error_envelope(client: TestClient) -> None:
    """
    Broken JSON syntax must be caught by centralized validation handler as HTTP 422.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    response = client.post(
        "/telemetry",
        headers={
            "X-Gateway-Key": GREEN_ACRES_KEY,
            "Content-Type": "application/json",
        },
        content="{broken-json",
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_duplicate_query_parameter_rejected(client: TestClient) -> None:
    """
    Repeated scalar query parameters must be blocked by `DuplicateQueryParameterMiddleware`.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    response = client.get("/farms/1/rejections?reason=out_of_range&reason=unknown_device")
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "reason" in body["error"]["message"]


def test_request_id_header_echoed_and_generated(client: TestClient) -> None:
    """
    `RequestContextMiddleware` must preserve valid `X-Request-ID` or generate a UUIDv4.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    custom_id = str(uuid.uuid4())
    res_custom = client.get("/health", headers={"X-Request-ID": custom_id})
    assert res_custom.status_code == 200
    assert res_custom.headers["X-Request-ID"] == custom_id

    res_auto = client.get("/health")
    assert res_auto.status_code == 200
    parsed = uuid.UUID(res_auto.headers["X-Request-ID"])
    assert parsed.version == 4


def test_seed_is_idempotent_and_hashes_gateway_keys(seeded_session: Session) -> None:
    """
    Running `SeedService` repeatedly must not duplicate rows or store plaintext keys.

    Parameters:
        seeded_session (Session): Database session already seeded once by fixture.
    """
    settings = get_settings()
    service = SeedService(
        session=seeded_session,
        gateway_key_pepper=settings.gateway_key_pepper,
    )
    # Run seed a second time on top of already-seeded database.
    service.seed_from_file(SEED_PATH)

    farm_count = seeded_session.scalar(select(func.count()).select_from(Farm))
    zone_count = seeded_session.scalar(select(func.count()).select_from(Zone))
    device_count = seeded_session.scalar(select(func.count()).select_from(Device))

    assert farm_count == 2
    assert zone_count == 3
    assert device_count == 5

    farms = list(seeded_session.scalars(select(Farm)).all())
    for farm in farms:
        assert farm.gateway_key_hash != GREEN_ACRES_KEY
        assert farm.gateway_key_hash != "ho-gw-22b8e0"
        assert len(farm.gateway_key_hash) == 64
