"""
Time-Series Analytics, Pagination & Query API Tests.

Covers:
    - Out-of-order ingestion sorted chronologically by `GET /devices/{id}/readings`.
    - UTC storage and ISO 8601 UTC output when ingested with `+05:30` offsets.
    - Deterministic `(ts, id)` cursor pagination (including identical timestamps)
      and `from` / `to` filters.
    - Gap detection (`> 30 min` threshold vs exact `30 min` boundary) and
      missing 15-minute slot calculation.
    - Daily rollups grouped by `Asia/Kolkata` local calendar date (testing UTC
      midnight vs IST midnight boundary), rounding to 1 decimal, completeness
      percentage (`received / 96 * 100`), and empty days returning 0/null.
    - Irrigation event segmentation: continuous positive runs, zero-value
      termination, >15-min missing-reading splitting, single-reading events,
      and midnight-crossing boundary date filtering.
    - Farm rejections endpoint and `?reason=` filtering.
"""

from fastapi.testclient import TestClient

GREEN_ACRES_KEY = "ga-gw-7f3c91"


def _ingest(client: TestClient, readings: list[dict[str, object]]) -> None:
    """
    Helper posting valid readings to Green Acres during test setup.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
        readings (list[dict[str, object]]): Valid sensor reading payloads.
    """
    res = client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json={"readings": readings},
    )
    assert res.status_code == 200
    assert res.json()["rejected"] == []


def test_device_readings_cursor_pagination_and_utc_normalization(client: TestClient) -> None:
    """
    Readings ingested out of order and with +05:30 offsets must be returned sorted
    in UTC with deterministic cursor pagination across identical timestamps.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    _ingest(
        client,
        [
            {"device_id": "GA-Z1-FLOW", "seq": 3, "ts": "2026-11-10T06:00:00+05:30", "value": 30.0},
            {"device_id": "GA-Z1-FLOW", "seq": 1, "ts": "2026-11-10T00:00:00Z", "value": 10.0},
            {"device_id": "GA-Z1-FLOW", "seq": 2, "ts": "2026-11-10T00:15:00Z", "value": 20.0},
            # Tie timestamp with seq 2 to verify (ts, id) tie-breaker determinism
            {"device_id": "GA-Z1-FLOW", "seq": 4, "ts": "2026-11-10T00:15:00Z", "value": 25.0},
        ],
    )

    page1 = client.get("/devices/GA-Z1-FLOW/readings?limit=2")
    assert page1.status_code == 200
    b1 = page1.json()
    assert b1["has_more"] is True
    assert b1["next_cursor"] is not None
    assert [item["seq"] for item in b1["items"]] == [1, 2]
    assert b1["items"][0]["ts"] == "2026-11-10T00:00:00Z"

    page2 = client.get(f"/devices/GA-Z1-FLOW/readings?limit=2&cursor={b1['next_cursor']}")
    assert page2.status_code == 200
    b2 = page2.json()
    assert b2["has_more"] is False
    assert b2["next_cursor"] is None
    # Note: 06:00+05:30 == 00:30Z, which comes after both 00:15Z readings.
    assert [item["seq"] for item in b2["items"]] == [4, 3]
    assert b2["items"][1]["ts"] == "2026-11-10T00:30:00Z"

    # Filtered range + invalid cursor checks
    filtered = client.get(
        "/devices/GA-Z1-FLOW/readings?from=2026-11-10T00:15:00Z&to=2026-11-10T00:15:00Z"
    )
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 2

    bad_cursor = client.get("/devices/GA-Z1-FLOW/readings?cursor=not-a-valid-cursor")
    assert bad_cursor.status_code == 422
    assert bad_cursor.json()["error"]["code"] == "VALIDATION_ERROR"


def test_gap_detection_threshold_and_missing_slot_counts(client: TestClient) -> None:
    """
    Exact 30-min intervals are NOT gaps; intervals > 30 min report accurate
    `from`, `to`, and `missing_readings`.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    _ingest(
        client,
        [
            {"device_id": "GA-Z2-MOIST", "seq": 1, "ts": "2026-11-11T00:00:00Z", "value": 30.0},
            # 30 minutes later -> NOT a gap (strictly > 30 min required)
            {"device_id": "GA-Z2-MOIST", "seq": 2, "ts": "2026-11-11T00:30:00Z", "value": 30.2},
            # 45 minutes later -> gap with 2 missing 15-min slots (00:45, 01:00)
            {"device_id": "GA-Z2-MOIST", "seq": 3, "ts": "2026-11-11T01:15:00Z", "value": 30.5},
            # 135 minutes later -> gap with 8 missing 15-min slots
            {"device_id": "GA-Z2-MOIST", "seq": 4, "ts": "2026-11-11T03:30:00Z", "value": 31.0},
        ],
    )

    res = client.get("/devices/GA-Z2-MOIST/gaps")
    assert res.status_code == 200
    assert res.json() == {
        "device_id": "GA-Z2-MOIST",
        "gaps": [
            {
                "from": "2026-11-11T00:30:00Z",
                "to": "2026-11-11T01:15:00Z",
                "missing_readings": 2,
            },
            {
                "from": "2026-11-11T01:15:00Z",
                "to": "2026-11-11T03:30:00Z",
                "missing_readings": 8,
            },
        ],
    }


def test_daily_rollup_asia_kolkata_boundary_and_empty_days(client: TestClient) -> None:
    """
    Verify UTC->Asia/Kolkata local-day grouping, rounding, completeness, and empty days.

    2026-11-09T18:15:00Z == 2026-11-09T23:45:00+05:30 -> local date 2026-11-09.
    2026-11-09T18:30:00Z == 2026-11-10T00:00:00+05:30 -> local date 2026-11-10.
    2026-11-11 has zero readings -> 0 water, null moisture, 0.0% completeness.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    _ingest(
        client,
        [
            {"device_id": "GA-Z1-FLOW", "seq": 1, "ts": "2026-11-09T18:15:00Z", "value": 100.5},
            {"device_id": "GA-Z1-FLOW", "seq": 2, "ts": "2026-11-09T18:30:00Z", "value": 250.25},
            {"device_id": "GA-Z1-MOIST", "seq": 1, "ts": "2026-11-09T18:30:00Z", "value": 31.24},
            {"device_id": "GA-Z1-MOIST", "seq": 2, "ts": "2026-11-09T18:45:00Z", "value": 34.55},
        ],
    )

    res = client.get("/zones/1/daily?from=2026-11-09&to=2026-11-11")
    assert res.status_code == 200
    body = res.json()
    assert body["zone_id"] == 1
    assert body["timezone"] == "Asia/Kolkata"
    assert len(body["days"]) == 3

    nov_09, nov_10, nov_11 = body["days"]

    assert nov_09["date"] == "2026-11-09"
    assert nov_09["water_litres"] == 100.5
    assert nov_09["avg_moisture"] is None
    assert nov_09["min_moisture"] is None
    assert nov_09["completeness"] == [
        {
            "device_id": "GA-Z1-FLOW",
            "received_readings": 1,
            "expected_readings": 96,
            "percentage": 1.0,
        },
        {
            "device_id": "GA-Z1-MOIST",
            "received_readings": 0,
            "expected_readings": 96,
            "percentage": 0.0,
        },
    ]

    assert nov_10["date"] == "2026-11-10"
    assert nov_10["water_litres"] == 250.25
    assert nov_10["avg_moisture"] == 32.9
    assert nov_10["min_moisture"] == 31.2
    assert nov_10["completeness"] == [
        {
            "device_id": "GA-Z1-FLOW",
            "received_readings": 1,
            "expected_readings": 96,
            "percentage": 1.0,
        },
        {
            "device_id": "GA-Z1-MOIST",
            "received_readings": 2,
            "expected_readings": 96,
            "percentage": 2.1,
        },
    ]

    assert nov_11 == {
        "date": "2026-11-11",
        "water_litres": 0.0,
        "avg_moisture": None,
        "min_moisture": None,
        "completeness": [
            {
                "device_id": "GA-Z1-FLOW",
                "received_readings": 0,
                "expected_readings": 96,
                "percentage": 0.0,
            },
            {
                "device_id": "GA-Z1-MOIST",
                "received_readings": 0,
                "expected_readings": 96,
                "percentage": 0.0,
            },
        ],
    }


def test_irrigation_event_splitting_and_midnight_boundary_filtering(client: TestClient) -> None:
    """
    Verify irrigation event detection across zero-value termination, missing-slot
    splitting, single-reading validity, and midnight-crossing date filtering.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    _ingest(
        client,
        [
            # Event 1: single positive reading terminated by zero
            {"device_id": "GA-Z1-FLOW", "seq": 1, "ts": "2026-11-10T00:00:00Z", "value": 0.0},
            {"device_id": "GA-Z1-FLOW", "seq": 2, "ts": "2026-11-10T00:15:00Z", "value": 400.0},
            {"device_id": "GA-Z1-FLOW", "seq": 3, "ts": "2026-11-10T00:30:00Z", "value": 0.0},
            # Event 2 & 3: missing 01:15 slot splits consecutive positive readings
            {"device_id": "GA-Z1-FLOW", "seq": 4, "ts": "2026-11-10T01:00:00Z", "value": 300.0},
            {"device_id": "GA-Z1-FLOW", "seq": 5, "ts": "2026-11-10T01:30:00Z", "value": 450.0},
            {"device_id": "GA-Z1-FLOW", "seq": 6, "ts": "2026-11-10T01:45:00Z", "value": 450.0},
            {"device_id": "GA-Z1-FLOW", "seq": 7, "ts": "2026-11-10T02:00:00Z", "value": 0.0},
            # Event 4: crosses IST midnight!
            # 2026-11-10T18:15Z = 2026-11-10T23:45+05:30 (Nov 10 local)
            # 2026-11-10T18:30Z = 2026-11-11T00:00+05:30 (Nov 11 local)
            {"device_id": "GA-Z1-FLOW", "seq": 8, "ts": "2026-11-10T18:15:00Z", "value": 500.0},
            {"device_id": "GA-Z1-FLOW", "seq": 9, "ts": "2026-11-10T18:30:00Z", "value": 500.0},
        ],
    )

    all_events = client.get("/zones/1/irrigation-events")
    assert all_events.status_code == 200
    assert all_events.json()["events"] == [
        {
            "start": "2026-11-10T00:15:00Z",
            "end": "2026-11-10T00:15:00Z",
            "readings": 1,
            "total_litres": 400.0,
        },
        {
            "start": "2026-11-10T01:00:00Z",
            "end": "2026-11-10T01:00:00Z",
            "readings": 1,
            "total_litres": 300.0,
        },
        {
            "start": "2026-11-10T01:30:00Z",
            "end": "2026-11-10T01:45:00Z",
            "readings": 2,
            "total_litres": 900.0,
        },
        {
            "start": "2026-11-10T18:15:00Z",
            "end": "2026-11-10T18:30:00Z",
            "readings": 2,
            "total_litres": 1000.0,
        },
    ]

    # Filtering to 2026-11-10 local keeps Event 4 intact because its start is 23:45 IST on Nov 10.
    nov10_only = client.get("/zones/1/irrigation-events?from=2026-11-10&to=2026-11-10")
    assert nov10_only.status_code == 200
    assert len(nov10_only.json()["events"]) == 4

    # Filtering to 2026-11-11 local excludes Event 4 because its start was Nov 10 local.
    nov11_only = client.get("/zones/1/irrigation-events?from=2026-11-11&to=2026-11-11")
    assert nov11_only.status_code == 200
    assert nov11_only.json()["events"] == []


def test_farm_rejections_query_and_reason_filter(client: TestClient) -> None:
    """
    Verify `GET /farms/{id}/rejections` filtering and invalid reason handling.

    Parameters:
        client (TestClient): Seeded FastAPI test client.
    """
    client.post(
        "/telemetry",
        headers={"X-Gateway-Key": GREEN_ACRES_KEY},
        json={
            "readings": [
                {"device_id": "NOPE", "seq": 1, "ts": "2026-11-10T00:00:00Z", "value": 1.0},
                {"device_id": "GA-Z1-MOIST", "seq": 1, "ts": "2026-11-10T00:00:00Z", "value": 150.0},
            ]
        },
    )

    all_res = client.get("/farms/1/rejections")
    assert all_res.status_code == 200
    assert all_res.json()["count"] == 2

    filtered = client.get("/farms/1/rejections?reason=out_of_range")
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["count"] == 1
    assert body["items"][0]["reason"] == "out_of_range"
    assert body["items"][0]["raw_payload"]["value"] == 150.0

    invalid_reason = client.get("/farms/1/rejections?reason=not_a_reason")
    assert invalid_reason.status_code == 422
    assert invalid_reason.json()["error"]["code"] == "VALIDATION_ERROR"
