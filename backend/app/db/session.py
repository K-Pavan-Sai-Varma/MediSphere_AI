"""Lazy SQLAlchemy engine setup; importing this module never connects to PostgreSQL."""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Create the SQLAlchemy engine only when database access is requested.

    SQLAlchemy opens connections lazily, so creating the engine does not require
    PostgreSQL to be running. No tables are created by this module.
    """

    database_url = get_settings().database_url
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set it in backend/.env before "
            "using database features."
        )

    parsed_url = make_url(database_url)
    if parsed_url.drivername in {"postgres", "postgresql"}:
        # Neon provides standard PostgreSQL URLs; use the project's installed
        # psycopg 3 driver without requiring a separate psycopg2 package.
        parsed_url = parsed_url.set(drivername="postgresql+psycopg")
    return create_engine(parsed_url, pool_pre_ping=True)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Return a reusable synchronous session factory for the application."""

    return sessionmaker(
        bind=get_engine(),
        autocommit=False,
        autoflush=False,
    )


def get_db() -> Generator[Session, None, None]:
    """Yield one database session and close it after the request finishes."""

    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
