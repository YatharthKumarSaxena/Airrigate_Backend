"""
Pytest Fixtures & Test Database Isolation Module.

Layer: Automated Testing Infrastructure.
Interacts with: `app.main`, `app.configs.database`, `app.models.Base`,
    and `SeedService`.

Responsibilities:
    - Configure deterministic test environment variables before importing `app.main`.
    - Support running against real PostgreSQL when `TEST_DATABASE_URL` is set
      (e.g., in Docker Compose or CI), or fall back to an isolated temporary
      SQLite database with foreign keys enabled for zero-dependency local runs.
    - Provide clean, seeded database sessions and FastAPI `TestClient` instances
      for every test function.
"""

from collections.abc import Generator
import os
from pathlib import Path
import tempfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

# Provide required bootstrap variables before importing `app.main` so module-level
# configuration validation succeeds cleanly in isolated test environments.
_TEST_TMP_DIR = tempfile.mkdtemp(prefix="airrigate_test_")
_DEFAULT_SQLITE_URL = f"sqlite:///{Path(_TEST_TMP_DIR) / 'test_airrigate.db'}"
_EFFECTIVE_TEST_DB_URL = os.environ.get("TEST_DATABASE_URL", _DEFAULT_SQLITE_URL)

os.environ["APP_ENV"] = "testing"
os.environ["DATABASE_URL"] = _EFFECTIVE_TEST_DB_URL
os.environ["GATEWAY_KEY_PEPPER"] = "test-airrigate-pepper-secret-key"
os.environ["LOG_LEVEL"] = "WARNING"

from app.configs.database import get_db_session  # noqa: E402
from app.configs.settings import get_settings  # noqa: E402
from app.main import create_application  # noqa: E402
from app.models import Base  # noqa: E402
from app.services.bootstrap.seed_service import SeedService  # noqa: E402

SEED_JSON_PATH = Path(__file__).resolve().parent.parent / "data" / "seed.json"


def _build_test_engine(db_url: str) -> Engine:
    """
    Construct a SQLAlchemy engine tailored for either PostgreSQL or SQLite tests.

    Parameters:
        db_url (str): Target test database URL.

    Returns:
        Engine: Configured SQLAlchemy engine.
    """
    if db_url.startswith("sqlite"):
        engine = create_engine(
            db_url,
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
        )

        # SQLite disables foreign-key enforcement by default; enable it so
        # FK/cascade tests behave consistently with PostgreSQL.
        @event.listens_for(engine, "connect")
        def _enable_sqlite_fk(dbapi_connection: object, _record: object) -> None:
            """
            Enable SQLite foreign-key enforcement on every newly opened connection.

            Parameters:
                dbapi_connection (object): Raw sqlite3 DBAPI connection object.
                _record (object): SQLAlchemy pool connection record (unused).
            """
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_engine(db_url, pool_pre_ping=True, future=True)


@pytest.fixture(scope="session")
def test_engine() -> Generator[Engine, None, None]:
    """
    Session-scoped database engine with schema created once for the test run.

    Yields:
        Engine: Connected SQLAlchemy engine with all ORM tables created.
    """
    get_settings.cache_clear()
    engine = _build_test_engine(_EFFECTIVE_TEST_DB_URL)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture(scope="function")
def db_session_factory(test_engine: Engine) -> Generator[sessionmaker[Session], None, None]:
    """
    Provide a clean database state before each test function by clearing all tables.

    Parameters:
        test_engine (Engine): Session-scoped SQLAlchemy engine.

    Yields:
        sessionmaker[Session]: Factory producing clean, isolated sessions.
    """
    factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )
    with factory() as session:
        # Delete in reverse foreign-key dependency order for clean isolation.
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(table.delete())
        if test_engine.dialect.name == "postgresql":
            # Reset PostgreSQL sequences so farm/zone IDs remain deterministic (1, 2, ...).
            for seq_name in ("farms_id_seq", "zones_id_seq", "readings_id_seq", "rejections_id_seq"):
                session.execute(text(f"ALTER SEQUENCE {seq_name} RESTART WITH 1"))
        session.commit()
    yield factory


@pytest.fixture(scope="function")
def db_session(db_session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """
    Yield an isolated SQLAlchemy session for direct service/repository tests.

    Parameters:
        db_session_factory (sessionmaker[Session]): Cleaned per-test session factory.

    Yields:
        Session: Active database session closed automatically after test completion.
    """
    with db_session_factory() as session:
        yield session


@pytest.fixture(scope="function")
def seeded_session(db_session: Session) -> Session:
    """
    Populate the test database with `data/seed.json` before executing the test.

    Parameters:
        db_session (Session): Isolated per-test SQLAlchemy session.

    Returns:
        Session: The same session after committing seeded farms, zones, and devices.
    """
    settings = get_settings()
    SeedService(session=db_session, gateway_key_pepper=settings.gateway_key_pepper).seed_from_file(
        SEED_JSON_PATH
    )
    return db_session


@pytest.fixture(scope="function")
def client(
    db_session_factory: sessionmaker[Session],
    seeded_session: Session,  # noqa: ARG001 - ensures seed data is committed before API calls.
) -> Generator[TestClient, None, None]:
    """
    FastAPI `TestClient` backed by the isolated test `db_session_factory`.

    Parameters:
        db_session_factory (sessionmaker[Session]): Factory injected into `get_db_session`.
        seeded_session (Session): Fixture dependency guaranteeing seed data exists.

    Yields:
        TestClient: Configured FastAPI test client with dependency overrides active.
    """
    app = create_application()

    def _override_db_session() -> Generator[Session, None, None]:
        """Yield a request-scoped test session and roll back on unhandled errors."""
        with db_session_factory() as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = _override_db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
