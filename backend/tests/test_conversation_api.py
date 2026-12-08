"""Authenticated conversation and message-history API tests."""

from collections.abc import Generator
from datetime import datetime, timezone
from types import SimpleNamespace

import jwt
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
from app.repositories.message_repository import create_message


TEST_SIGNING_SECRET = "isolated-api-test-signing-secret-with-32-bytes"


@pytest.fixture
def conversation_api(
    db_session: Session,
    repository_users: tuple[User, User],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, Session, User, User, str, str], None, None]:
    owner, other = repository_users
    settings = SimpleNamespace(
        jwt_secret=SecretStr(TEST_SIGNING_SECRET),
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
    )
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    app.dependency_overrides[get_db] = lambda: db_session
    owner_token = security.create_access_token(str(owner.id))
    other_token = security.create_access_token(str(other.id))

    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, db_session, owner, other, owner_token, other_token
    finally:
        app.dependency_overrides.pop(get_db, None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_authenticated_conversation_creation_and_optional_title(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, _owner, _other, token, _other_token = conversation_api

    titled = client.post(
        "/api/v1/conversations",
        json={"title": "  Wellness question  "},
        headers=_auth(token),
    )
    untitled = client.post(
        "/api/v1/conversations",
        json={},
        headers=_auth(token),
    )

    assert titled.status_code == 201
    assert titled.json()["title"] == "Wellness question"
    assert "user_id" not in titled.json()
    assert untitled.status_code == 201
    assert untitled.json()["title"] is None


def test_conversation_list_is_owned_and_paginated(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, _owner, _other, token, other_token = conversation_api
    for title in ("One", "Two", "Three"):
        assert client.post(
            "/api/v1/conversations",
            json={"title": title},
            headers=_auth(token),
        ).status_code == 201
    assert client.post(
        "/api/v1/conversations",
        json={"title": "Private to other"},
        headers=_auth(other_token),
    ).status_code == 201

    full_page = client.get(
        "/api/v1/conversations?limit=100&offset=0",
        headers=_auth(token),
    )
    response = client.get(
        "/api/v1/conversations?limit=2&offset=1",
        headers=_auth(token),
    )

    assert full_page.status_code == 200
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["conversations"]) == 2
    assert (payload["limit"], payload["offset"]) == (2, 1)
    assert all(item["title"] != "Private to other" for item in payload["conversations"])
    all_ids = [item["id"] for item in full_page.json()["conversations"]]
    assert [item["id"] for item in payload["conversations"]] == all_ids[1:3]


def test_retrieve_owned_conversation_and_hide_unowned_conversation(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, _owner, _other, token, other_token = conversation_api
    created = client.post(
        "/api/v1/conversations",
        json={"title": "Owned"},
        headers=_auth(token),
    ).json()

    own_response = client.get(
        f"/api/v1/conversations/{created['id']}",
        headers=_auth(token),
    )
    other_response = client.get(
        f"/api/v1/conversations/{created['id']}",
        headers=_auth(other_token),
    )
    missing_response = client.get(
        "/api/v1/conversations/99999",
        headers=_auth(token),
    )

    assert own_response.status_code == 200
    assert own_response.json()["title"] == "Owned"
    assert other_response.status_code == 404
    assert missing_response.status_code == 404
    assert other_response.json() == missing_response.json()


def test_rename_owned_conversation_and_reject_unowned_update(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, _owner, _other, token, other_token = conversation_api
    created = client.post(
        "/api/v1/conversations",
        json={"title": "Before"},
        headers=_auth(token),
    ).json()
    path = f"/api/v1/conversations/{created['id']}"

    updated = client.patch(path, json={"title": "After"}, headers=_auth(token))
    unauthorized = client.patch(
        path,
        json={"title": "Not allowed"},
        headers=_auth(other_token),
    )

    assert updated.status_code == 200
    assert updated.json()["title"] == "After"
    assert unauthorized.status_code == 404


def test_delete_owned_conversation_returns_empty_204_and_cascades_messages(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, db, owner, _other, token, other_token = conversation_api
    conversation = client.post(
        "/api/v1/conversations",
        json={"title": "To delete"},
        headers=_auth(token),
    ).json()
    message = create_message(
        db,
        conversation_id=conversation["id"],
        user_id=owner.id,
        role="user",
        content="Test message",
    )
    message_id = message.id
    db.commit()
    path = f"/api/v1/conversations/{conversation['id']}"

    unauthorized = client.delete(path, headers=_auth(other_token))
    deleted = client.delete(path, headers=_auth(token))

    assert unauthorized.status_code == 404
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert db.scalar(
        select(Message.id).where(Message.id == message_id)
    ) is None


def test_owned_message_history_is_chronological_and_paginated(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, db, owner, _other, token, _other_token = conversation_api
    conversation = client.post(
        "/api/v1/conversations",
        json={},
        headers=_auth(token),
    ).json()
    messages = [
        create_message(
            db,
            conversation_id=conversation["id"],
            user_id=owner.id,
            role="user" if index % 2 == 0 else "assistant",
            content=f"Message {index}",
        )
        for index in range(3)
    ]
    for index, message in enumerate(messages):
        message.created_at = datetime(2026, 5, 1 + index, tzinfo=timezone.utc)
    db.commit()

    response = client.get(
        f"/api/v1/conversations/{conversation['id']}/messages?limit=2&offset=1",
        headers=_auth(token),
    )

    assert response.status_code == 200
    payload = response.json()
    assert [message["content"] for message in payload["messages"]] == [
        "Message 1",
        "Message 2",
    ]
    assert (payload["limit"], payload["offset"]) == (2, 1)


def test_owned_conversation_with_no_messages_returns_empty_list(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, _owner, _other, token, _other_token = conversation_api
    conversation = client.post(
        "/api/v1/conversations",
        json={},
        headers=_auth(token),
    ).json()

    response = client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=_auth(token),
    )

    assert response.status_code == 200
    assert response.json()["messages"] == []


def test_other_user_cannot_access_conversation_message_history(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, db, owner, _other, token, other_token = conversation_api
    conversation = client.post(
        "/api/v1/conversations",
        json={},
        headers=_auth(token),
    ).json()
    create_message(
        db,
        conversation_id=conversation["id"],
        user_id=owner.id,
        role="assistant",
        content="Private history",
    )
    db.commit()

    response = client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=_auth(other_token),
    )

    assert response.status_code == 404
    assert "Private history" not in response.text


@pytest.mark.parametrize(
    ("path", "method", "kwargs"),
    [
        ("/api/v1/conversations", "get", {"params": {"limit": 101}}),
        ("/api/v1/conversations", "get", {"params": {"offset": -1}}),
        ("/api/v1/conversations/0", "get", {}),
        ("/api/v1/conversations/-1", "get", {}),
        ("/api/v1/conversations/not-an-id", "get", {}),
        ("/api/v1/conversations/1/messages", "get", {"params": {"limit": 101}}),
        ("/api/v1/conversations/1/messages", "get", {"params": {"offset": -1}}),
    ],
)
def test_invalid_ids_and_pagination_are_rejected(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
    path: str,
    method: str,
    kwargs: dict[str, object],
) -> None:
    client, _db, _owner, _other, token, _other_token = conversation_api

    response = getattr(client, method)(path, headers=_auth(token), **kwargs)

    assert response.status_code == 422


def test_invalid_request_data_and_mass_assignment_are_rejected(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, _owner, _other, token, _other_token = conversation_api

    blank_title = client.post(
        "/api/v1/conversations",
        json={"title": "  "},
        headers=_auth(token),
    )
    supplied_owner = client.post(
        "/api/v1/conversations",
        json={"user_id": 999},
        headers=_auth(token),
    )
    blank_rename = client.patch(
        "/api/v1/conversations/1",
        json={"title": " "},
        headers=_auth(token),
    )

    assert blank_title.status_code == 422
    assert supplied_owner.status_code == 422
    assert blank_rename.status_code == 422


@pytest.mark.parametrize("authorization", [None, "Bearer malformed"])
def test_missing_or_invalid_token_is_rejected(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
    authorization: str | None,
) -> None:
    client, _db, _owner, _other, _token, _other_token = conversation_api
    headers = {"Authorization": authorization} if authorization else None

    response = client.get("/api/v1/conversations", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_expired_token_is_rejected(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, _db, owner, _other, _token, _other_token = conversation_api
    now = int(datetime.now(timezone.utc).timestamp())
    expired = jwt.encode(
        {"sub": str(owner.id), "iat": now - 120, "exp": now - 60},
        TEST_SIGNING_SECRET,
        algorithm="HS256",
    )

    response = client.get("/api/v1/conversations", headers=_auth(expired))

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_inactive_user_cannot_access_conversations(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
) -> None:
    client, db, owner, _other, token, _other_token = conversation_api
    owner.is_active = False
    db.commit()

    response = client.get("/api/v1/conversations", headers=_auth(token))

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_database_failure_rolls_back_without_exposing_internal_details(
    conversation_api: tuple[TestClient, Session, User, User, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, db, _owner, _other, token, _other_token = conversation_api

    def insert_then_fail(
        session: Session,
        *,
        user_id: int,
        title: str | None = None,
    ) -> Conversation:
        session.add(Conversation(user_id=user_id, title=title))
        session.flush()
        raise RuntimeError("private database failure detail")

    monkeypatch.setattr(conversation_routes, "create_conversation", insert_then_fail)

    response = client.post(
        "/api/v1/conversations",
        json={"title": "Rollback me"},
        headers=_auth(token),
    )

    assert response.status_code == 500
    assert response.json() == {
        "detail": "The conversation request could not be completed."
    }
    assert "private database failure detail" not in response.text
    assert db.scalar(select(Conversation.id)) is None
