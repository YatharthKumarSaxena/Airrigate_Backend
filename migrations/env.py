"""
Alembic Migration Environment Module.

Layer: Database Migrations.
Interacts with: `app.bootstrap`, `app.configs.settings`, `app.models.Base`,
    and PostgreSQL via SQLAlchemy.

Responsibilities:
    - Bootstrap environment configuration so `DATABASE_URL` is resolved identically
      in local CLI runs and Docker Compose startup.
    - Expose `Base.metadata` for schema inspection and offline/online migrations.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.bootstrap.env_defaults import apply_env_defaults
from app.configs.settings import get_settings
from app.models import Base

# Load `.env` and apply non-secret defaults before reading Settings.
apply_env_defaults()

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Override sqlalchemy.url dynamically from typed Settings rather than hardcoding
# database credentials inside alembic.ini.
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """
    Execute Alembic migrations in offline SQL-script generation mode.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Execute Alembic migrations against a live database connection.
    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
