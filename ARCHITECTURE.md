# Airrigate – Field Telemetry API Architecture

## 1. Reference Backend Architecture Analysis

Before designing the Python/FastAPI service, we analyzed `Reference_Backend_Service/` (a Node.js/Express microservice) to extract its core architectural discipline and adapt those principles idiomatically to Python 3.11+, FastAPI, Pydantic, and SQLAlchemy 2.x.

### 1.1 Application Initialization Sequence

In `Reference_Backend_Service/server.js`, startup follows a strict deterministic sequence:
1. **Environment Loading & Expansion**: `dotenv.config()` + `dotenvExpand.expand()`.
2. **Configuration Defaults**: `src/bootstrap/env.defaults.js` populates safe non-secret defaults (`PORT_NUMBER`, `NODE_ENV`, etc.) without ever hardcoding credentials or secrets.
3. **Environment Validation**: `src/bootstrap/env.validator.js` runs fail-fast checks on required environment variables (`DB_URL`, secrets, enums) and exits cleanly (`process.exit(1)`) if invalid.
4. **Database Connection**: `mongoose.connect(DB_URL)` establishes persistence connectivity before accepting traffic.
5. **Service / Resource Initialization**: Bootstrap services initialize runtime dependencies.
6. **Application Startup**: `app.listen(PORT_NUMBER)` begins serving requests.

**Python/FastAPI Equivalent**:
- `app/bootstrap/env_defaults.py` loads `.env` via `python-dotenv` (optional in container environments where env vars are injected directly) and applies safe non-secret defaults into `os.environ` via `setdefault`.
- `app/bootstrap/env_validator.py` validates required configuration and enum constraints, failing fast with clear diagnostics before app boot.
- `app/configs/settings.py` exposes a typed `Settings` object via `pydantic-settings` (`BaseSettings`) with explicit field validation (e.g., positive batch limits, valid log levels).
- `app/configs/database.py` manages the SQLAlchemy 2.x engine and `sessionmaker` factory.
- `app/main.py` coordinates startup inside FastAPI's `lifespan` async/sync context manager: validating config, verifying database connectivity (`SELECT 1`), and cleanly disposing of the connection pool on shutdown.

---

### 1.2 Middleware Pipeline & Ordering

In `Reference_Backend_Service/src/app.js`, Express middleware registration explicitly notes `// Order is VERY IMPORTANT`:
1. `corsMiddleware` — sets CORS headers and handles `OPTIONS` preflight early.
2. `globalLimiter` — protects downstream parsers and handlers.
3. `express.json()` / `cookieParser()` — parses request payload.
4. `malformedJsonHandler` — intercepts JSON `SyntaxError`s uniformly.
5. `duplicateQueryParameterHandler` — rejects ambiguous repeated query params (`?a=1&a=2`).
6. `@routes/index` — mounts domain routers.
7. `unknownRouteHandler` — catch-all 404 JSON response.

**Python/FastAPI Equivalent**:
FastAPI/Starlette processes middleware in reverse registration order (outermost registered last, or using `app.add_middleware` / `@app.middleware("http")`), combined with exception handlers and `Depends(...)` injection:
1. **Request ID & Structured Logging Middleware** (`app/middlewares/common/request_context.py`): Outermost layer. Assigns or validates `X-Request-ID` (UUID), binds it to a `contextvars.ContextVar` so every log line in controllers/services/repositories carries `request_id`, records request duration, and injects `X-Request-ID` onto the HTTP response header.
2. **CORS Middleware** (`CORSMiddleware` from Starlette): Configured from `Settings.CORS_ORIGINS`.
3. **Duplicate Query Parameter Guard** (`app/middlewares/handlers/duplicate_query_middleware.py`): Inspects raw ASGI query parameters before route handlers execute and raises a structured `422`/`400` error if a single-value parameter is supplied multiple times.
4. **Centralized Exception Handlers** (`app/middlewares/handlers/exception_handlers.py`): Replaces Express `error-handler.response.js` + `malformedJsonHandler` + `unknownRouteHandler`. Catches:
   - Custom domain exceptions (`AppError`, `UnauthorizedError`, `NotFoundError`, `PayloadTooLargeError`, `ValidationError`)
   - FastAPI `RequestValidationError` (including malformed JSON bodies and invalid query/path types -> `422` with structured JSON `{ "error": { "code": ..., "message": ..., "details": ... } }`)
   - Starlette `HTTPException` (including `404` for unknown routes)
   - Unhandled `Exception` (logged with stack trace + `request_id`, returning safe `500` JSON without leaking internals).

---

### 1.3 Middleware Factories & Reusable Validation

In `Reference_Backend_Service/src/middlewares/factory/`, validation is constructed declaratively via factory functions:
- `validate-request-body.middleware-factory.js` (`checkBodyPresence`, `checkQueryPresence`, `checkParamsPresence`)
- `field-validation.middleware-factory.js` (`validateBody`, `validateQuery`, `validateParams` with rules for `enum`, `regex`, `length`)
- `validate-json-request.middleware-factory.js`

**Python/FastAPI Equivalent**:
In FastAPI, Pydantic models (`schemas/`) natively replace boilerplate presence/type/length/enum middleware for standard endpoints. However, the **factory pattern** remains genuinely valuable in two places in Airrigate:
1. **Reusable Validation & Dependency Factories** (`app/factories/validation_factory.py`):
   - `require_entity_exists(entity_name, loader_fn)`: A dependency factory that resolves a path resource (`Farm`, `Zone`, `Device`) through its repository and raises a standardized `NotFoundError` (`404`) if absent—eliminating repeated 404 boilerplate across controllers.
   - `enforce_max_batch_size(max_items)`: Reusable request-envelope guard for `POST /telemetry` ensuring batches exceeding `500` items return `413 Payload Too Large` before item-level ingestion runs.
   - `create_field_validator(...)` / reusable timestamp & range validators in `app/utils/validators.py` used by the ingestion pipeline.
2. **Gateway Authentication Dependency** (`app/middlewares/common/gateway_auth.py`):
   - Extracts `X-Gateway-Key`, hashes it consistently (`HMAC-SHA256` / `SHA-256`), looks up the matching `Farm` via `FarmRepository`, and raises `UnauthorizedError` (`401`) if missing or invalid.

---

### 1.4 Service & Repository Layers

In `Reference_Backend_Service`:
- **Controllers** (`src/controllers/`) extract request inputs, invoke a service, and format HTTP responses.
- **Services** (`src/services/`) own business rules, state transitions, and orchestration, returning structured outcomes.
- **Service Factories** (`src/services/factory/`) construct parameterized services (e.g., list/filter services).

For Airrigate, we strengthen data access isolation by adding an explicit **Repository Layer**:
```text
Routes (Endpoint registration + FastAPI Depends)
  ↓
Controllers (HTTP request unpacking, calling services, mapping DTOs)
  ↓
Services (Domain logic: validation rules, timezone rollups, gaps, irrigation events)
  ↓
Repositories (PostgreSQL queries via SQLAlchemy 2.x, ON CONFLICT DO NOTHING, cursor pagination)
  ↓
Database (PostgreSQL with constraints & indexes)
```

---

## 2. Request Lifecycle

1. **Incoming HTTP Request** arrives at FastAPI ASGI server (`uvicorn`).
2. **Request Context Middleware** extracts/generates `X-Request-ID`, initializes structured JSON log context, and starts timer.
3. **CORS & Query Guard Middleware** handles preflight and rejects duplicate single-value query parameters.
4. **Routing & Dependency Injection**:
   - FastAPI matches the route in `app/routes/`.
   - Route dependencies run:
     - `get_db_session()` yields a SQLAlchemy `Session` (committed/rolled back cleanly).
     - On `POST /telemetry`: `authenticate_gateway()` validates `X-Gateway-Key` (`401` on failure) and injects the authenticated `Farm`.
     - On `GET` resource endpoints: resource-existence dependency verifies the device/zone/farm exists (`404` on missing).
   - Pydantic parses the request envelope (`TelemetryBatchRequest` accepts `readings: list[dict[str, Any]]` so malformed individual readings do *not* abort the entire batch with `422`; batch length > 500 triggers `413`).
5. **Controller** delegates validated HTTP parameters/payload to the appropriate Service.
6. **Service** executes business logic (e.g. sequential 5-rule reading validation, `ZoneInfo` local-day grouping, gap/event computation) using Repositories.
7. **Repository** executes parameterized SQLAlchemy 2.x statements against PostgreSQL.
8. **Response / Exception Formatting**:
   - Success returns typed Pydantic response schemas with UTC ISO 8601 timestamps.
   - Any raised `AppError` or validation error flows into centralized exception handlers returning `{ "error": { "code": "...", "message": "..." } }`.
9. **Request Context Middleware** logs structured access summary (`method`, `path`, `status_code`, `duration_ms`, `request_id`) and sets `X-Request-ID` header.

---

## 3. Database Architecture

### 3.1 Entity Relationship Model

```text
farms (1) ────< (N) zones (1) ────< (N) devices (1) ────< (N) readings
  │
  └────< (N) rejections
```

### 3.2 Tables, Constraints, and Indexes

1. **`farms`**
   - `id`: `INTEGER` PK, autoincrement.
   - `name`: `VARCHAR(120)` NOT NULL, `UNIQUE`.
   - `timezone`: `VARCHAR(64)` NOT NULL (IANA timezone, e.g., `Asia/Kolkata`).
   - `gateway_key_hash`: `VARCHAR(128)` NOT NULL, `UNIQUE`.
   - **Indexes**:
     - `ix_farms_gateway_key_hash` (`UNIQUE` on `gateway_key_hash`): Enables $O(1)$ indexed authentication lookup on every `POST /telemetry` call without storing plaintext keys.

2. **`zones`**
   - `id`: `INTEGER` PK, autoincrement.
   - `farm_id`: `INTEGER` FK -> `farms.id` (`ON DELETE CASCADE`), NOT NULL.
   - `name`: `VARCHAR(120)` NOT NULL.
   - `area_hectares`: `DOUBLE PRECISION` NOT NULL, `CHECK (area_hectares > 0)`.
   - `UNIQUE (farm_id, name)` for idempotent seeding.
   - **Indexes**:
     - `ix_zones_farm_id` on `farm_id`: Speeds up farm-to-zone hierarchy joins and ownership checks.

3. **`devices`**
   - `id`: `VARCHAR(64)` PK (e.g., `GA-Z1-FLOW`).
   - `zone_id`: `INTEGER` FK -> `zones.id` (`ON DELETE CASCADE`), NOT NULL.
   - `type`: `VARCHAR(32)` NOT NULL, `CHECK (type IN ('flow_meter', 'soil_moisture'))`.
   - **Indexes**:
     - `ix_devices_zone_id` on `zone_id`: Accelerates fetching all devices belonging to a zone for daily rollups and irrigation events.

4. **`readings`**
   - `id`: `BIGINT` PK, autoincrement (also serves as deterministic cursor tie-breaker).
   - `device_id`: `VARCHAR(64)` FK -> `devices.id` (`ON DELETE CASCADE`), NOT NULL.
   - `seq`: `INTEGER` NOT NULL, `CHECK (seq >= 0)`.
   - `ts`: `TIMESTAMPTZ` NOT NULL (always normalized to UTC).
   - `value`: `DOUBLE PRECISION` NOT NULL.
   - `created_at`: `TIMESTAMPTZ` NOT NULL DEFAULT `now()`.
   - `UNIQUE (device_id, seq)` (`uq_readings_device_seq`): Mandatory constraint enforcing idempotent ingestion at the database level.
   - **Indexes**:
     - `ix_readings_device_ts_id` on `(device_id, ts, id)`: Composite B-tree index supporting range queries (`from`..`to`), sorted time-series reads (`ORDER BY ts ASC, id ASC`), cursor pagination (`(ts, id) > (:cursor_ts, :cursor_id)`), gap detection, and zone analytics without full-table scans or filesorts.

5. **`rejections`**
   - `id`: `BIGINT` PK, autoincrement.
   - `farm_id`: `INTEGER` FK -> `farms.id` (`ON DELETE CASCADE`), NOT NULL.
   - `received_at`: `TIMESTAMPTZ` NOT NULL DEFAULT `now()`.
   - `raw_payload`: `JSONB` NOT NULL.
   - `reason`: `VARCHAR(64)` NOT NULL.
   - **Indexes**:
     - `ix_rejections_farm_reason_received` on `(farm_id, reason, received_at DESC, id DESC)`: Accelerates `GET /farms/{id}/rejections` both with and without `?reason=...` filtering while keeping newest rejections first.

---

## 4. Key Engineering Decisions

1. **Tolerant Batch Envelope for `POST /telemetry`**:
   Pydantic validates only the outer `{ "readings": [...] }` JSON object structure (must be a list of JSON objects). Individual readings are validated manually in `TelemetryIngestionService` in the exact 5-step order required by the specification so that malformed timestamps, out-of-range numbers, or unknown devices are recorded in `rejections` with their original index rather than causing a `422` rejection of the entire batch.
2. **Concurrency-Safe Idempotency via PostgreSQL `ON CONFLICT DO NOTHING`**:
   Even when two identical batches arrive concurrently, PostgreSQL evaluates `INSERT INTO readings (...) VALUES (...) ON CONFLICT (device_id, seq) DO NOTHING RETURNING id, device_id, seq`. Comparing inserted rows against candidate rows tells us the exact accepted vs. duplicate count atomically without race conditions.
   *(Note on intra-batch duplicates: if the same `(device_id, seq)` appears twice inside one HTTP request, the first valid occurrence is attempted and the second is detected against the batch set / DB conflict and counted as a duplicate.)*
3. **Gateway Key Hashing**:
   Gateway keys are hashed using HMAC-SHA256 (with a configurable server pepper `GATEWAY_KEY_PEPPER`) before storage in `farms.gateway_key_hash`. Deterministic hashing allows direct indexed DB lookup while keeping plaintext keys out of PostgreSQL. `hmac.compare_digest` is used when verifying hashes.
4. **Cursor-Based Pagination (`GET /devices/{id}/readings`)**:
   Uses an opaque URL-safe Base64 JSON cursor encoding `{"ts": "<iso-utc>", "id": <int>}`. Queries filter `(ts, id) > (cursor_ts, cursor_id)` with `ORDER BY ts ASC, id ASC LIMIT limit + 1`. This handles identical timestamps deterministically and remains $O(\log N)$ regardless of depth (unlike `OFFSET`).
5. **Time-Series Analytics (SQL vs. Python)**:
   PostgreSQL stores and filters readings in UTC using the composite index `(device_id, ts, id)`. Grouping by farm-local calendar dates (`zoneinfo.ZoneInfo`), gap detection (`> 30 min`), and irrigation event state-machine splitting (`value > 0`, split on `0` or `> 15 min` delta) are implemented in pure, well-tested Python service modules. This keeps complex stateful sequence logic explicit, readable, and easy to unit test and modify during live interview walkthroughs, while PostgreSQL handles indexed range filtering.
6. **Timezone Correctness**:
   All incoming timestamps must include an explicit offset or `Z` (naive timestamps fail `invalid_timestamp`). Parsed timestamps are normalized to `datetime.timezone.utc` before storage and always serialized as UTC ISO 8601 strings (`...Z` or `+00:00`). Local timezone conversion (`ZoneInfo(farm.timezone)`) occurs exclusively when computing local calendar dates for `/zones/{id}/daily` and `/zones/{id}/irrigation-events`.
