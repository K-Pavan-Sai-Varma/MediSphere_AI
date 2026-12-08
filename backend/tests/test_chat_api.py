"""Isolated tests for the authenticated AI message endpoint."""

from collections.abc import Generator, Sequence
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Mapping
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import conversations as conversation_routes
from app.core import security
from app.db.session import get_db
from app.main import app
from app.models import Conversation, Message, User
from app.repositories.conversation_repository import create_conversation
from app.repositories.message_repository import create_message
from app.services import chat_service
from app.services.groq_service import (
    GroqAuthenticationError,
    GroqConfigurationError,
    GroqModelError,
    GroqProviderError,
    GroqRateLimitError,
    GroqResponseError,
    GroqTimeoutError,
    GroqTruncatedResponseError,
)


TEST_SIGNING_SECRET = "isolated-chat-test-signing-secret-with-32-bytes"


class FakeAI:
    def __init__(self, result: str = "General wellness information.") -> None:
        self.result = result
        self.calls: list[tuple[list[Mapping[str, str]], str]] = []
        self.on_call = None
        self.error: Exception | None = None

    def generate_response(
        self,
        previous_messages: Sequence[Mapping[str, str]],
        latest_user_message: str,
    ) -> str:
        self.calls.append((list(previous_messages), latest_user_message))
        if self.on_call is not None:
            self.on_call()
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def chat_api(
    db_session: Session,
    repository_users: tuple[User, User],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, Session, User, User, str, str, FakeAI], None, None]:
    owner, other = repository_users
    settings = SimpleNamespace(
        jwt_secret=SecretStr(TEST_SIGNING_SECRET),
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
    )
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    ai = FakeAI()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[conversation_routes.get_groq_ai_service] = lambda: ai
    owner_token = security.create_access_token(str(owner.id))
    other_token = security.create_access_token(str(other.id))
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, db_session, owner, other, owner_token, other_token, ai
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(conversation_routes.get_groq_ai_service, None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _new_conversation(db: Session, owner: User, title: str | None = None) -> Conversation:
    conversation = create_conversation(db, user_id=owner.id, title=title)
    db.commit()
    return conversation


def test_authenticated_message_persists_pair_and_passes_latest_once(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    create_message(
        db,
        conversation_id=conversation.id,
        user_id=owner.id,
        role="user",
        content="Prior question",
    )
    create_message(
        db,
        conversation_id=conversation.id,
        user_id=owner.id,
        role="assistant",
        content="Prior answer",
    )
    db.commit()

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "  How can I sleep better?  "},
        headers=_auth(token),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["conversation_id"] == conversation.id
    assert body["user_message"]["role"] == "user"
    assert body["user_message"]["content"] == "How can I sleep better?"
    assert body["assistant_message"]["role"] == "assistant"
    assert body["assistant_message"]["content"] == ai.result
    assert "hashed_password" not in response.text
    assert len(ai.calls) == 1
    history, latest = ai.calls[0]
    assert history == [
        {"role": "user", "content": "Prior question"},
        {"role": "assistant", "content": "Prior answer"},
    ]
    assert latest == "How can I sleep better?"
    assert sum(item["content"] == latest for item in history) == 0
    stored = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.id)
        ).all()
    )
    assert [item.role for item in stored] == ["user", "assistant", "user", "assistant"]
    assert len(stored) == 4


def test_read_transaction_is_released_before_ai_call(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    def assert_read_transaction_closed() -> None:
        assert not db.in_transaction()

    ai.on_call = assert_read_transaction_closed

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "A general health question"},
        headers=_auth(token),
    )

    assert response.status_code == 201


def test_overlapping_send_for_same_conversation_returns_retryable_conflict(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)

    with app.state.conversation_locks.hold(conversation.id):
        response = client.post(
            f"/api/v1/conversations/{conversation.id}/messages",
            json={"content": "Synthetic concurrent test question"},
            headers=_auth(token),
        )

    assert response.status_code == 409
    assert response.headers["retry-after"] == "2"
    assert ai.calls == []


def test_cross_user_cannot_probe_conversation_lock_state(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, _token, other_token, ai = chat_api
    conversation = _new_conversation(db, owner)

    with app.state.conversation_locks.hold(conversation.id):
        response = client.post(
            f"/api/v1/conversations/{conversation.id}/messages",
            json={"content": "Synthetic cross-user test question"},
            headers=_auth(other_token),
        )

    assert response.status_code == 404
    assert "already being generated" not in response.text
    assert ai.calls == []


def test_first_successful_turn_sets_normalized_short_title(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, _ai = chat_api
    conversation = _new_conversation(db, owner)
    long_question = "   " + ("A wellness question " * 8) + "   "

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": long_question},
        headers=_auth(token),
    )

    db.refresh(conversation)
    assert response.status_code == 201
    assert conversation.title == ("A wellness question " * 3).rstrip()
    assert len(conversation.title) <= 60


def test_existing_conversation_title_is_preserved(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, _ai = chat_api
    conversation = _new_conversation(db, owner, "Existing title")

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "A question"},
        headers=_auth(token),
    )

    db.refresh(conversation)
    assert response.status_code == 201
    assert conversation.title == "Existing title"


def test_history_retrieval_is_bounded_and_chronological(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(chat_history_limit=2),
    )
    conversation = _new_conversation(db, owner)
    for index in range(4):
        create_message(
            db,
            conversation_id=conversation.id,
            user_id=owner.id,
            role="user" if index % 2 == 0 else "assistant",
            content=f"History {index}",
        )
    db.commit()

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "Latest"},
        headers=_auth(token),
    )

    assert response.status_code == 201
    assert ai.calls[0][0] == [
        {"role": "user", "content": "History 2"},
        {"role": "assistant", "content": "History 3"},
    ]
    assert ai.calls[0][1] == "Latest"


def test_conversation_timestamp_is_updated_by_chat_turn(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, _ai = chat_api
    conversation = _new_conversation(db, owner)
    old_timestamp = datetime.now(timezone.utc) - timedelta(days=1)
    conversation.updated_at = old_timestamp
    db.commit()

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "A question"},
        headers=_auth(token),
    )

    db.refresh(conversation)
    assert response.status_code == 201
    stored_timestamp = conversation.updated_at.replace(tzinfo=timezone.utc)
    assert stored_timestamp > old_timestamp


@pytest.mark.parametrize(
    ("authorization", "inactive", "expected"),
    [
        (None, False, 401),
        ("Bearer malformed", False, 401),
        ("valid", True, 401),
    ],
)
def test_authentication_is_required_before_provider_call(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
    authorization: str | None,
    inactive: bool,
    expected: int,
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    if inactive:
        owner.is_active = False
        db.commit()
    headers = _auth(token) if authorization == "valid" else {}
    if authorization and authorization != "valid":
        headers["Authorization"] = authorization

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "A question"},
        headers=headers,
    )

    assert response.status_code == expected
    assert response.headers["www-authenticate"] == "Bearer"
    assert ai.calls == []


def test_invalid_ids_and_payloads_are_rejected_without_ai_calls(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    cases = [
        ("not-an-id", {"content": "Question"}),
        ("0", {"content": "Question"}),
        (str(conversation.id), {"content": "  "}),
        (str(conversation.id), {"content": "x" * 4001}),
        (str(conversation.id), {"content": "Question", "role": "assistant"}),
        (str(conversation.id), {"content": "Question", "user_id": owner.id}),
    ]

    for path_id, body in cases:
        response = client.post(
            f"/api/v1/conversations/{path_id}/messages",
            json=body,
            headers=_auth(token),
        )
        assert response.status_code == 422
    assert ai.calls == []


def test_missing_and_cross_user_conversations_are_hidden_from_provider(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, other, token, other_token, ai = chat_api
    conversation = _new_conversation(db, owner)

    missing = client.post(
        "/api/v1/conversations/999999/messages",
        json={"content": "Question"},
        headers=_auth(token),
    )
    unowned = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "Question"},
        headers=_auth(other_token),
    )

    assert missing.status_code == unowned.status_code == 404
    assert missing.json() == unowned.json()
    assert ai.calls == []
    assert db.scalar(select(Message.id)) is None


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (GroqConfigurationError("private config detail"), 503),
        (GroqAuthenticationError("private credential detail"), 503),
        (GroqModelError("private model detail"), 503),
        (GroqProviderError("private provider detail"), 503),
        (GroqRateLimitError("private provider detail"), 429),
        (GroqTimeoutError("private timeout detail"), 504),
        (GroqResponseError("private response detail"), 502),
        (GroqTruncatedResponseError("private truncation detail"), 502),
    ],
)
def test_provider_failures_are_sanitized_and_do_not_persist_partial_pair(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
    error: Exception,
    status_code: int,
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    ai.error = error

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "A private health question"},
        headers=_auth(token),
    )

    assert response.status_code == status_code
    assert "private" not in response.text
    assert "A private health question" not in response.text
    assert db.scalar(select(Message.id)) is None


def test_provider_network_failures_are_sanitized(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    ai.error = GroqProviderError("network contained sensitive detail")

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "Question"},
        headers=_auth(token),
    )

    assert response.status_code == 503
    assert "sensitive detail" not in response.text


def test_deleted_conversation_during_generation_returns_not_found(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)

    def delete_during_generation() -> None:
        current = db.get(Conversation, conversation.id)
        assert current is not None
        db.delete(current)
        db.commit()

    ai.on_call = delete_during_generation
    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "Question"},
        headers=_auth(token),
    )

    assert response.status_code == 404
    assert db.scalar(select(Message.id)) is None


def test_persistence_failure_rolls_back_both_messages(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, db, owner, _other, token, _other_token, _ai = chat_api
    conversation = _new_conversation(db, owner)
    original_create = chat_service.create_message
    calls = 0

    def fail_assistant_insert(*args: object, **kwargs: object) -> Message | None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("database detail must remain private")
        return original_create(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(chat_service, "create_message", fail_assistant_insert)
    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "Question"},
        headers=_auth(token),
    )

    assert response.status_code == 500
    assert "database detail" not in response.text
    assert db.scalar(select(Message.id)) is None


def test_invalid_ai_response_is_sanitized(
    chat_api: tuple[TestClient, Session, User, User, str, str, FakeAI],
) -> None:
    client, db, owner, _other, token, _other_token, ai = chat_api
    conversation = _new_conversation(db, owner)
    ai.error = GroqResponseError("contains raw provider response")

    response = client.post(
        f"/api/v1/conversations/{conversation.id}/messages",
        json={"content": "Question"},
        headers=_auth(token),
    )

    assert response.status_code == 502
    assert "raw provider response" not in response.text
    assert db.scalar(select(Message.id)) is None
