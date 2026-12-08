"""Alembic environment using application settings and model metadata."""

from alembic import context

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_engine
from app.models import User  # noqa: F401 - registers mapped models on Base.metadata


config = context.config
target_metadata = Base.metadata


def _configure_database_url() -> None:
    database_url = get_settings().database_url
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set it in backend/.env before "
            "running Alembic."
        )

    # Escape percent signs for ConfigParser interpolation without displaying the URL.
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))


def run_migrations_offline() -> None:
    """Configure migrations without creating a database connection."""

    _configure_database_url()
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations through the application's existing SQLAlchemy engine."""

    _configure_database_url()
    connectable = get_engine()

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
