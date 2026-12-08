"""Shared isolated SQLite fixtures for repository tests."""

from collections.abc import Generator

import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import User


@pytest.fixture(autouse=True)
def reset_process_rate_limits() -> Generator[None, None, None]:
    """Keep process-local production limits from coupling independent tests."""

    from app.main import app

    app.state.rate_limiter.clear()
    yield
    app.state.rate_limiter.clear()


@pytest.fixture
def sqlite_engine() -> Generator[Engine, None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection: object, connection_record: object) -> None:
        del connection_record
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(sqlite_engine: Engine) -> Generator[Session, None, None]:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def repository_users(db_session: Session) -> tuple[User, User]:
    first_user = User(
        username="first-user",
        email="first@example.test",
        hashed_password="hash-one",
    )
    second_user = User(
        username="second-user",
        email="second@example.test",
        hashed_password="hash-two",
    )
    db_session.add_all([first_user, second_user])
    db_session.commit()
    return first_user, second_user
