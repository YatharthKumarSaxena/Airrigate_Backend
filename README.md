# Airrigate – Field Telemetry API

## 1. Project Overview

**Airrigate – Field Telemetry API** is a backend service built with Python 3.11+, FastAPI, SQLAlchemy 2.x, Alembic, and PostgreSQL for ingesting agricultural irrigation sensor telemetry from farm gateways over unreliable rural networks.

Each farm is organized into irrigation **zones** containing:
- **`flow_meter`** sensors reporting litres delivered in the previous 15-minute window (`0–2000` L).
- **`soil_moisture`** sensors reporting soil moisture percentage every 15 minutes (`0–100`%).

Because gateways upload over intermittent rural links, batches arrive late, out of order, duplicated, or containing invalid readings. The service:
1. Authenticates farm gateways via hashed `X-Gateway-Key` credentials.
2. Validates every reading independently in strict rule order without failing the entire batch on a single bad reading.
3. Guarantees database-level idempotency under concurrent uploads via PostgreSQL `UNIQUE (device_id, seq)` and `ON CONFLICT DO NOTHING`.
4. Stores all timestamps in UTC while computing daily rollups and date-filtered irrigation events in the farm's IANA local timezone (`zoneinfo.ZoneInfo`).

---

## 2. Architecture

The codebase follows a strict layered architecture inspired by the reference service's separation of concerns, adapted idiomatically to Python and FastAPI:

```text
Routes (FastAPI APIRouter + Depends)
  ↓
Controllers (HTTP request unpacking, boundary guards, DTO wiring)
  ↓
Services (Ordered 5-rule ingestion, ZoneInfo rollups, gap & event logic)
  ↓
Repositories (PostgreSQL queries via SQLAlchemy 2.x, ON CONFLICT DO NOTHING, keyset cursors)
  ↓
PostgreSQL Database (Constraints, Composite Indexes, JSONB, TIMESTAMPTZ)
```

For a detailed comparison with the reference Node.js/Express service and architectural rationale, see [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## 3. Technology Stack

- **Language**: Python 3.11+ (verified on Python 3.13 locally, `python:3.11-slim` in Docker)
- **API Framework**: FastAPI 0.115.6 + Uvicorn
- **Validation & Settings**: Pydantic v2 + `pydantic-settings` + `python-dotenv`
- **Database & ORM**: PostgreSQL 16 + SQLAlchemy 2.0.36 + `psycopg` v3
- **Migrations**: Alembic 1.14.0
- **Testing**: `pytest` + `httpx` / FastAPI `TestClient`
- **Containers & CI**: Docker, Docker Compose, GitHub Actions

---

## 4. Folder Structure

```text
Airrigate_Backend/
├── app/
│   ├── main.py                         # Boot sequence, lifespan DB probe, middleware & routes
│   ├── bootstrap/
│   │   ├── env_defaults.py             # Safe non-secret defaults & .env loading
│   │   └── env_validator.py            # Fail-fast configuration validation
│   ├── configs/
│   │   ├── constants.py                # Domain enums, bounds, error codes, header names
│   │   ├── database.py                 # SQLAlchemy engine, sessionmaker, get_db_session
│   │   └── settings.py                 # Typed Pydantic BaseSettings
│   ├── controllers/                    # Thin HTTP controllers (telemetry, devices, zones, farms)
│   ├── factories/
│   │   └── validation_factory.py       # Reusable 404 existence & batch/range guard factories
│   ├── middlewares/
│   │   ├── common/
│   │   │   ├── gateway_auth.py         # X-Gateway-Key HMAC-SHA256 verification
│   │   │   └── request_context.py      # X-Request-ID correlation & structured JSON logs
│   │   └── handlers/
│   │       ├── duplicate_query_middleware.py
│   │       └── exception_handlers.py   # Centralized JSON error formatter
│   ├── models/                         # SQLAlchemy 2.x ORM models & UtcDateTimeColumn
│   ├── repositories/
│   │   ├── interfaces/                 # typing.Protocol contracts
│   │   └── postgres/                   # Concrete SQLAlchemy/PostgreSQL repositories
│   ├── routes/                         # FastAPI APIRouter endpoint definitions
│   ├── schemas/                        # Pydantic v2 request/response contracts
│   ├── services/
│   │   ├── analytics/                  # Reading pagination, gaps, daily rollups, events
│   │   ├── bootstrap/                  # Idempotent SeedService
│   │   └── ingestion/                  # Ordered 5-rule TelemetryIngestionService
│   └── utils/                          # Security, JSON logger, datetime, cursor, exceptions
├── data/
│   ├── seed.json
│   └── telemetry.jsonl
├── migrations/                         # Alembic environment and initial PostgreSQL schema
├── scripts/
│   ├── seed.py                         # `python -m scripts.seed`
│   └── replay.py                       # `python -m scripts.replay`
├── tests/                              # Pytest unit, integration, and concurrency tests
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
├── requirements.txt
├── .env.example
├── ARCHITECTURE.md
└── README.md
```

---

## 5. Database Schema

```text
farms (1) ────< (N) zones (1) ────< (N) devices (1) ────< (N) readings
  │
  └────< (N) rejections
```

| Table | Columns |
| :--- | :--- |
| `farms` | `id` (PK), `name` (UNIQUE), `timezone` (IANA), `gateway_key_hash` (UNIQUE) |
| `zones` | `id` (PK), `farm_id` (FK -> `farms.id` CASCADE), `name`, `area_hectares` |
| `devices` | `id` (VARCHAR PK), `zone_id` (FK -> `zones.id` CASCADE), `type` |
| `readings` | `id` (BIGSERIAL PK), `device_id` (FK -> `devices.id` CASCADE), `seq`, `ts` (TIMESTAMPTZ), `value`, `created_at` (TIMESTAMPTZ) |
| `rejections` | `id` (BIGSERIAL PK), `farm_id` (FK -> `farms.id` CASCADE), `received_at` (TIMESTAMPTZ), `raw_payload` (JSONB), `reason` |

---

## 6. Important Constraints and Indexes

### Constraints
- `uq_readings_device_seq`: `UNIQUE (device_id, seq)` on `readings` — enforces idempotent ingestion at the database level so concurrent or repeated uploads never duplicate readings.
- `ck_devices_device_type_valid`: `CHECK (type IN ('flow_meter', 'soil_moisture'))` — guarantees only valid sensor types exist.
- `ck_zones_area_positive`: `CHECK (area_hectares > 0)` — prevents invalid zero/negative zone sizes.
- `ck_readings_seq_non_negative`: `CHECK (seq >= 0)` — enforces non-negative monotonic sequence numbers.
- `uq_zones_farm_name`: `UNIQUE (farm_id, name)` — enables idempotent zone seeding.
- Cascading foreign keys (`ON DELETE CASCADE`) across `farm -> zone -> device -> reading` and `farm -> rejection`.

### Indexes (and Why Each Exists)
- `ix_farms_gateway_key_hash` (`UNIQUE` on `farms.gateway_key_hash`): Enables $O(1)$ indexed authentication lookup for every `POST /telemetry` request without storing plaintext keys.
- `ix_zones_farm_id` (`zones.farm_id`): Accelerates farm-to-zone joins when loading all devices authorized for an incoming gateway batch.
- `ix_devices_zone_id` (`devices.zone_id`): Speeds up listing all devices in a zone for daily rollups and irrigation events.
- `ix_readings_device_ts_id` (`readings(device_id, ts, id)`): Composite covering B-tree index supporting range queries (`from`..`to`), chronological sorting, gap detection, and `(ts, id)` keyset cursor pagination in a single index scan.
- `ix_rejections_farm_reason_received` (`rejections(farm_id, reason, received_at, id)`): Accelerates `GET /farms/{id}/rejections` both with and without `?reason=` filtering while returning newest rejections first.

---

## 7. Request Lifecycle

1. **Bootstrap**: At startup, `app/main.py` applies env defaults, validates required env vars, configures structured JSON logging, and verifies PostgreSQL connectivity (`SELECT 1`).
2. **Request Context Middleware**: Assigns/validates `X-Request-ID`, binds it to a `ContextVar` for structured JSON log correlation, and records latency.
3. **CORS & Duplicate Query Guard**: Handles preflight headers and rejects repeated scalar query parameters (`?reason=a&reason=b` -> `422`).
4. **Route & Dependency Injection**:
   - Opens a request-scoped SQLAlchemy session (`get_db_session`).
   - Authenticates `X-Gateway-Key` (`401`) on `POST /telemetry` or verifies resource existence (`404`) via `require_resource_exists` on `GET` endpoints.
5. **Controller -> Service -> Repository**: Controller enforces HTTP guards (e.g., `> 500` readings -> `413`), delegates business logic to the service, and the service queries/persists via PostgreSQL repositories.
6. **Centralized Exception Handling**: Any `AppError`, validation failure, or unexpected error is serialized uniformly as `{ "error": { "code": "...", "message": "..." } }`.

---

## 8. Middleware and Validation Flow

### Tolerant Ingestion Pipeline (`POST /telemetry`)
1. **Gateway Auth (`401`)**: `X-Gateway-Key` is hashed via HMAC-SHA256 and matched against `farms.gateway_key_hash`.
2. **Batch Ceiling (`413`)**: Batches exceeding `500` items return `413 Payload Too Large` before item processing.
3. **Tolerant Envelope**: `TelemetryBatchRequest` parses `readings: list[dict]` so one bad timestamp or value does not cause FastAPI to reject the whole batch with `422`.
4. **Per-Reading Rules (strict order, stop at first failure)**:
   - Rule 1: Device exists and belongs to the authenticated farm -> `unknown_device`
   - Rule 2: `ts` is valid ISO 8601 with explicit timezone (naive rejected) -> `invalid_timestamp`
   - Rule 3: `ts` <= server UTC time + 5 minutes -> `future_timestamp`
   - Rule 4: Finite number within `0–2000` (`flow_meter`) or `0–100` (`soil_moisture`) -> `out_of_range`
   - Rule 5: `(device_id, seq)` not already stored -> skip as duplicate via intra-batch set + PostgreSQL `INSERT ... ON CONFLICT (device_id, seq) DO NOTHING RETURNING ...`

### SQL vs. Python Choice for Time-Series Analytics
PostgreSQL handles UTC filtering and deterministic `(ts, id)` ordering via the composite index `(device_id, ts, id)`, while Python services compute local-day grouping (`ZoneInfo`), gap detection, and irrigation-event state machines. Keeping stateful sequence splitting in pure Python makes edge cases (midnight-crossing events, >15-min gap splits, 1-reading events, empty days) straightforward to read, unit test, and evolve during interviews, while relying on indexed PostgreSQL range scans for data retrieval.

---

## 9. API Endpoint Documentation & Examples

Interactive OpenAPI documentation is served at **`http://localhost:8000/docs`**.

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service liveness probe |
| `POST` | `/telemetry` | Ingest up to 500 readings (`X-Gateway-Key` auth) |
| `GET` | `/devices/{id}/readings` | Chronological readings with `from`, `to`, `limit`, and Base64 `(ts, id)` `cursor` |
| `GET` | `/devices/{id}/gaps` | Intervals > 30 min apart with `from`, `to`, and `missing_readings` |
| `GET` | `/zones/{id}/daily` | Daily `water_litres`, `avg_moisture`, `min_moisture`, and per-device `completeness` in farm local time |
| `GET` | `/zones/{id}/irrigation-events` | Continuous positive flow runs split by `0` or > 15-min gaps |
| `GET` | `/farms/{id}/rejections` | Rejected payloads for a farm, filterable by `reason` |

### Authentication (`X-Gateway-Key`)
- `POST /telemetry` requires the `X-Gateway-Key` HTTP header matching a seeded farm's hashed `gateway_key_hash` (HMAC-SHA256 with `GATEWAY_KEY_PEPPER`).
- Sample keys from `data/seed.json` (for local/Docker testing):
  - **Green Acres** (`farm_id=1`): `ga-gw-7f3c91`
  - **Hill Orchard** (`farm_id=2`): `ho-gw-22b8e0`
- Missing or unrecognized keys return HTTP `401`:
  ```json
  {
    "error": {
      "code": "UNAUTHORIZED",
      "message": "Invalid gateway credentials"
    }
  }
  ```

### Example Requests & Responses

1. **Ingest Telemetry Batch (`POST /telemetry`)**
```bash
curl -s -X POST http://localhost:8000/telemetry \
  -H "Content-Type: application/json" \
  -H "X-Gateway-Key: ga-gw-7f3c91" \
  -d '{
    "readings": [
      {"device_id": "GA-Z1-FLOW", "seq": 1001, "ts": "2026-11-10T00:45:00Z", "value": 450.5},
      {"device_id": "GA-Z1-MOIST", "seq": 1001, "ts": "2026-11-10T00:45:00Z", "value": 134.0}
    ]
  }'
```
Response (`200 OK`):
```json
{
  "accepted": 1,
  "duplicates": 0,
  "rejected": [
    {"index": 1, "reason": "out_of_range"}
  ]
}
```

2. **Paginated Device Readings (`GET /devices/{id}/readings`)**
```bash
curl -s "http://localhost:8000/devices/GA-Z1-FLOW/readings?from=2026-11-10T00:45:00Z&limit=2"
```
Response (`200 OK`):
```json
{
  "device_id": "GA-Z1-FLOW",
  "items": [
    {"id": 97, "device_id": "GA-Z1-FLOW", "seq": 26, "ts": "2026-11-10T00:45:00Z", "value": 463.8},
    {"id": 101, "device_id": "GA-Z1-FLOW", "seq": 27, "ts": "2026-11-10T01:00:00Z", "value": 452.1}
  ],
  "next_cursor": "eyJ0cyI6IjIwMjYtMTEtMTBUMDE6MDA6MDBaIiwiaWQiOjEwMX0=",
  "has_more": true
}
```

3. **Device Gaps (`GET /devices/{id}/gaps`)**
```bash
curl -s "http://localhost:8000/devices/GA-Z2-MOIST/gaps"
```
Response (`200 OK`):
```json
{
  "device_id": "GA-Z2-MOIST",
  "gaps": [
    {"from": "2026-11-11T07:15:00Z", "to": "2026-11-11T09:30:00Z", "missing_readings": 8}
  ]
}
```

4. **Daily Zone Summary (`GET /zones/{id}/daily`)**
```bash
curl -s "http://localhost:8000/zones/1/daily?from=2026-11-10&to=2026-11-10"
```

5. **Irrigation Events (`GET /zones/{id}/irrigation-events`)**
```bash
curl -s "http://localhost:8000/zones/1/irrigation-events?from=2026-11-10&to=2026-11-10"
```

6. **Farm Rejections (`GET /farms/{id}/rejections`)**
```bash
curl -s "http://localhost:8000/farms/1/rejections?reason=unknown_device"
```

### Cursor Pagination Design (`GET /devices/{id}/readings`)
Cursors are URL-safe Base64 JSON tokens encoding `{"ts": "<utc-iso>", "id": <reading_id>}`. Queries execute PostgreSQL row-value comparison `(ts, id) > (cursor_ts, cursor_id)` with `ORDER BY ts ASC, id ASC LIMIT limit + 1`. Pairing `ts` with primary key `id` guarantees deterministic paging even when multiple readings share the same timestamp.

### Irrigation Event Date-Range Filtering
Date filters (`from` and `to`) on `GET /zones/{id}/irrigation-events` are evaluated against the **farm-local calendar date of each event's `start` timestamp**. Surrounding readings are queried with a 1-day buffer before segmentation so events crossing local midnight are never truncated.

---

## 10. Prerequisites & Environment Configuration

### Prerequisites
- **Docker** (24+) and **Docker Compose** (v2+) for containerized API + PostgreSQL 16 execution.
- **Python 3.11+** (only required if running scripts/tests directly on the host outside Docker).

### Environment Setup
Copy `.env.example` to `.env` for local runs (Docker Compose supplies container defaults automatically):

| Variable | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | Yes | — | SQLAlchemy PostgreSQL connection URI |
| `GATEWAY_KEY_PEPPER` | Yes | — | Server secret pepper for HMAC-SHA256 key hashing |
| `APP_ENV` | No | `development` | `development`, `testing`, `staging`, or `production` |
| `LOG_LEVEL` | No | `INFO` | Structured JSON log level |
| `MAX_TELEMETRY_BATCH_SIZE` | No | `500` | Max readings per `POST /telemetry` |

---

## 11. Docker Startup

Start PostgreSQL 16 (`localhost:5433` on host, `db:5432` internally) and the FastAPI service (automatically runs `alembic upgrade head` on startup):

```bash
docker compose up --build -d
docker compose ps
```

Verify health & Swagger UI:
- Health: `http://localhost:8000/health`
- Docs: `http://localhost:8000/docs`

---

## 12. Migration Instructions

Alembic runs automatically inside the `api` container on startup. To run migrations manually:

```bash
# Inside Docker
docker compose exec api alembic upgrade head

# Locally (with DATABASE_URL and GATEWAY_KEY_PEPPER configured)
alembic upgrade head
```

---

## 13. Seed Execution

Load `data/seed.json` idempotently (safe to run multiple times; hashes gateway keys before storing):

```bash
# Inside Docker
docker compose exec api python -m scripts.seed

# Locally
python -m scripts.seed
```

---

## 14. Replay Execution

Replay `data/telemetry.jsonl` in batches of 100 against the running API:

```bash
# Against Docker API from host
python -m scripts.replay --api-url http://localhost:8000 --batch-size 100

# Or inside Docker network
docker compose exec api python -m scripts.replay --api-url http://localhost:8000
```

---

## 15. Testing Instructions

```bash
# Inside Docker (isolated SQLite fallback)
docker compose exec api pytest -v

# Inside Docker against dedicated PostgreSQL 16 test database
docker compose exec db psql -U airrigate -d airrigate -c "CREATE DATABASE airrigate_test;"
docker compose exec -e TEST_DATABASE_URL=postgresql+psycopg://airrigate:airrigate_pass@db:5432/airrigate_test api pytest -v

# From host against Docker PostgreSQL (port 5433)
TEST_DATABASE_URL=postgresql+psycopg://airrigate:airrigate_pass@localhost:5433/airrigate_test pytest -v
```

*(Note: Running `pytest` resets tables in `TEST_DATABASE_URL`, so always point `TEST_DATABASE_URL` at a dedicated test database such as `airrigate_test` rather than your seeded `airrigate` database.)*

---

## 16. Sample Replay Totals

Observed output from running `python -m scripts.seed` followed by `python -m scripts.replay --batch-size 100` against `data/telemetry.jsonl`:

- **Total Sent**: `1150`
- **Accepted**: `1141`
- **Duplicates**: `3`
- **Rejected**: `6`
  - `future_timestamp`: `1` (`GA-Z2-MOIST`, `seq=9998`, `ts="2027-03-01T06:00:00Z"`)
  - `invalid_timestamp`: `1` (`GA-Z1-FLOW`, `seq=9999`, `ts="2026-11-11 25:00"`)
  - `out_of_range`: `2` (`GA-Z1-MOIST` `value=134.0`, `GA-Z2-FLOW` `value=-5.0`)
  - `unknown_device`: `2` (`GA-Z3-FLOW` non-existent, `HO-ZA-FLOW` belongs to Hill Orchard)

---

## 17. Daily Rollup Results

Observed responses from `GET /zones/1/daily?from=2026-11-10&to=2026-11-12` and `GET /zones/2/daily?from=2026-11-10&to=2026-11-12` (grouped in `Asia/Kolkata`):

### Zone 1 (`zone_id=1`, `Asia/Kolkata`)
| Date | Water (L) | Avg Moisture (%) | Min Moisture (%) | `GA-Z1-FLOW` Completeness | `GA-Z1-MOIST` Completeness |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `2026-11-10` | `2758.0` | `34.5` | `26.1` | `96/96 (100.0%)` | `95/96 (99.0%)` |
| `2026-11-11` | `2677.1` | `45.3` | `36.6` | `96/96 (100.0%)` | `96/96 (100.0%)` |
| `2026-11-12` | `2209.7` | `55.6` | `47.2` | `95/96 (99.0%)` | `96/96 (100.0%)` |

### Zone 2 (`zone_id=2`, `Asia/Kolkata`)
| Date | Water (L) | Avg Moisture (%) | Min Moisture (%) | `GA-Z2-FLOW` Completeness | `GA-Z2-MOIST` Completeness |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `2026-11-10` | `3605.0` | `37.7` | `25.9` | `96/96 (100.0%)` | `96/96 (100.0%)` |
| `2026-11-11` | `5404.5` | `50.9` | `36.4` | `95/96 (99.0%)` | `88/96 (91.7%)` |
| `2026-11-12` | `3600.4` | `57.3` | `54.6` | `96/96 (100.0%)` | `96/96 (100.0%)` |

---

## 18. Gap Analysis Results

Observed responses from `GET /devices/{id}/gaps`:
- `GA-Z1-FLOW`: `[]` (no gaps > 30 minutes)
- `GA-Z1-MOIST`: `[]` (no gaps > 30 minutes)
- `GA-Z2-FLOW`: `[]` (no gaps > 30 minutes)
- `GA-Z2-MOIST`:
  - `from`: `2026-11-11T07:15:00Z`, `to`: `2026-11-11T09:30:00Z`, `missing_readings`: `8`

---

## 19. Irrigation Events

Observed responses from `GET /zones/{id}/irrigation-events`:

### Zone 1 (`zone_id=1`, 7 events)
1. `2026-11-10T00:45:00Z` → `2026-11-10T01:30:00Z` | `readings=4` | `total_litres=1828.6`
2. `2026-11-10T12:45:00Z` → `2026-11-10T13:00:00Z` | `readings=2` | `total_litres=929.4`
3. `2026-11-11T00:45:00Z` → `2026-11-11T01:30:00Z` | `readings=4` | `total_litres=1810.7`
4. `2026-11-11T12:45:00Z` → `2026-11-11T13:00:00Z` | `readings=2` | `total_litres=866.4`
5. `2026-11-12T00:45:00Z` → `2026-11-12T00:45:00Z` | `readings=1` | `total_litres=402.5` *(split by missing 01:00Z slot)*
6. `2026-11-12T01:15:00Z` → `2026-11-12T01:30:00Z` | `readings=2` | `total_litres=925.1`
7. `2026-11-12T12:45:00Z` → `2026-11-12T13:00:00Z` | `readings=2` | `total_litres=882.1`

### Zone 2 (`zone_id=2`, 4 events)
1. `2026-11-10T00:15:00Z` → `2026-11-10T01:30:00Z` | `readings=6` | `total_litres=3605.0`
2. `2026-11-11T00:15:00Z` → `2026-11-11T01:30:00Z` | `readings=6` | `total_litres=3599.1`
3. `2026-11-11T10:45:00Z` → `2026-11-11T11:15:00Z` | `readings=3` | `total_litres=1805.4`
4. `2026-11-12T00:15:00Z` → `2026-11-12T01:30:00Z` | `readings=6` | `total_litres=3600.4`

---

## 20. Assumptions

- **Deterministic Gateway Key Hashing**: Gateway keys are hashed with HMAC-SHA256 using `GATEWAY_KEY_PEPPER` instead of per-row salted bcrypt so `POST /telemetry` can authenticate via an $O(1)$ indexed lookup on `farms.gateway_key_hash`.
- **Gap Calculation**: `missing_readings` is calculated as `(int(delta_seconds // 900) - 1)` when consecutive readings are strictly `> 30` minutes apart.
- **Irrigation Event Date Filter**: `from` and `to` filter events based on the farm-local calendar date of `event.start`.
- **Rejection Retention**: Every invalid reading in a batch is persisted in `rejections` (even if re-submitted), preserving exact raw payloads for gateway diagnostics.

---

## 21. Known Limitations

- **Host Port Mapping (`5433:5432`)**: `docker-compose.yml` exposes PostgreSQL on host port `5433` (while keeping `db:5432` inside the Compose network) to avoid colliding with any local PostgreSQL instance on `5432`.
- **No Rate Limiting**: Per-gateway rate limiting is not enabled yet (can be added cleanly as a Redis-backed or token-bucket dependency).
- **In-Memory Analytics Materialization**: Daily rollups and event segmentation load readings for the requested zone/window into Python memory; for multi-year queries, streaming or SQL window-function pushdown would be needed.

---

## 22. Potential Future Improvements

1. **Key Prefix + Argon2id/Bcrypt**: Store a short public key prefix for indexed lookup paired with Argon2id verification for stronger defense-in-depth.
2. **PostgreSQL Native TimescaleDB / Partitioning**: Range-partition `readings` monthly by `ts` for multi-year scalability.
3. **Per-Gateway Rate Limiting & Over-Irrigation Flag**: Implement the remaining optional bonus features (`over_irrigation` boolean on events when prior moisture >= 40%, and sliding-window rate limits per `farm_id`).
4. **Async SQLAlchemy (`asyncpg`)**: Switch from synchronous `psycopg` sessions to async pooling under high gateway concurrency.
