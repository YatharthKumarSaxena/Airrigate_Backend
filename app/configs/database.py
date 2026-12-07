"""
Database Connectivity & Session Management Module.

Layer: Configuration / Infrastructure.
Interacts with: `app.configs.settings`, `app.models.base`, FastAPI route dependencies,
    and CLI scripts (`scripts/seed.py`).

Responsibilities:
    - Construct and configure the SQLAlchemy 2.x Engine with connection health checks
      (`pool_pre_ping=True`) and UTC session initialization.
    - Provide `get_db_session()` generator dependency for FastAPI request-scoped
      transactions.
    - Provide `verify_database_connection()` for startup health verification.

Does NOT own:
    - Domain queries or table definitions (owned by Repositories and ORM Models).
"""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.configs.settings import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """
    Create and cache the SQLAlchemy Engine from validated application settings.

    Why `pool_pre_ping=True`:
        In Docker Compose or cloud networks, PostgreSQL may restart or drop idle
        connections; pre-pinging prevents stale-connection errors on the next request.

    Returns:
        Engine: Configured SQLAlchemy 2.x database engine.
    """
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        future=True,
    )


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """
    Return a cached SQLAlchemy `sessionmaker` bound to the application engine.

    Why `expire_on_commit=False`:
        Allows service/controller layers to safely access ORM attributes after
        `session.commit()` without triggering unexpected lazy-reload queries.

    Returns:
        sessionmaker[Session]: Configured session factory.
    """
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )


def get_db_session() -> Generator[Session, None, None]:
    """
    FastAPI dependency yielding a request-scoped SQLAlchemy database session.

    Transaction Lifecycle:
        - Yields an open `Session`.
        - Rolls back automatically if an unhandled exception propagates.
        - Always closes the session so connections return cleanly to the pool.

    Yields:
        Session: Active SQLAlchemy session for the current HTTP request.
    """
    session_factory = get_session_factory()
    session = session_factory()
    try:
        yield session
    except Exception:
        # Roll back any partial uncommitted work before propagating the error.
        session.rollback()
        raise
    finally:
        session.close()


def verify_database_connection() -> None:
    """
    Execute a lightweight `SELECT 1` probe to confirm PostgreSQL reachability at boot.

    Why this is required:
        Mirrors the reference backend's fail-fast DB check so startup fails
        immediately with a clear diagnostic if PostgreSQL is unreachable.

    Raises:
        SQLAlchemyError: If the database cannot be reached or queried.
    """
    engine = get_engine()
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
