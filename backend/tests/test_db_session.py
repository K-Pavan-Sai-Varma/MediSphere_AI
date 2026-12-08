"""Tests for SQLAlchemy session setup without a real database connection."""

from collections.abc import Generator
from unittest.mock import Mock

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import session as db_session


@pytest.fixture(autouse=True)
def clear_session_factory_cache() -> Generator[None, None, None]:
    db_session.get_session_factory.cache_clear()
    yield
    db_session.get_session_factory.cache_clear()


def test_session_factory_uses_existing_engine_and_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = Mock(spec=Engine)
    monkeypatch.setattr(db_session, "get_engine", lambda: engine)

    factory = db_session.get_session_factory()

    assert isinstance(factory, sessionmaker)
    assert factory.kw["bind"] is engine
    assert factory.kw["autocommit"] is False
    assert factory.kw["autoflush"] is False
    assert db_session.get_session_factory() is factory


def test_get_db_closes_session_when_generator_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Mock(spec=Session)
    factory = Mock(return_value=db)
    monkeypatch.setattr(db_session, "get_session_factory", lambda: factory)

    dependency = db_session.get_db()
    assert next(dependency) is db

    with pytest.raises(StopIteration):
        next(dependency)

    db.close.assert_called_once_with()


def test_get_db_closes_session_when_request_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Mock(spec=Session)
    factory = Mock(return_value=db)
    monkeypatch.setattr(db_session, "get_session_factory", lambda: factory)

    dependency = db_session.get_db()
    assert next(dependency) is db

    with pytest.raises(RuntimeError, match="request failed"):
        dependency.throw(RuntimeError("request failed"))

    db.close.assert_called_once_with()
