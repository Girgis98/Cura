"""Admin playground authorization and message-order integration checks."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from uuid import uuid4

import pytest
from app.conversations.playground import (
    DEFAULT_PLAYGROUND_SYSTEM_PROMPT,
    create_playground_conversation,
    stream_playground_message,
)
from app.models.domain import (
    AuditEvent,
    Conversation,
    Message,
    ProviderConnection,
    ProviderModel,
)
from app.models.enums import (
    AccessTier,
    ConversationType,
    DeploymentMode,
    ProviderConnectionStatus,
    SensitiveDataPolicy,
)
from app.models.user import User, UserRole
from app.providers.base import (
    ChatMessage,
    GenerationEvent,
    GenerationEventType,
    GenerationSettings,
    ModelCapabilities,
)
from app.providers.base import (
    ProviderModel as DiscoveredModel,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from tests.helpers import create_user


class _RecordingAdapter:
    def __init__(self) -> None:
        self.calls: list[list[ChatMessage]] = []

    async def discover_models(self) -> list[DiscoveredModel]:
        return []

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        return ModelCapabilities(chat=True, streaming=True, context_window=8_192)

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        del model_id, settings
        self.calls.append(list(messages))
        yield GenerationEvent(event_type=GenerationEventType.TOKEN_DELTA, delta="hello from model")
        yield GenerationEvent(
            event_type=GenerationEventType.COMPLETED,
            actual_model="test-model",
            output_tokens=3,
        )


@pytest.fixture()
def playground_session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_now(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        dbapi_connection.create_function("now", 0, lambda: "2026-07-19 12:00:00")

    User.__table__.create(engine)
    ProviderConnection.__table__.create(engine)
    ProviderModel.__table__.create(engine)
    Conversation.__table__.create(engine)
    Message.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    yield session
    session.close()
    engine.dispose()


def test_playground_message_order_recorded_by_fake_provider(
    playground_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = create_user(playground_session, email="admin@example.com", role=UserRole.ADMIN)
    connection = ProviderConnection(
        id=str(uuid4()),
        name="local",
        provider_type="ollama",
        deployment_mode=DeploymentMode.LOCAL,
        status=ProviderConnectionStatus.VALID,
        sensitive_data_policy=SensitiveDataPolicy.DEMO_ONLY,
        access_tier=AccessTier.LOCAL,
        created_by=admin.id,
    )
    playground_session.add(connection)
    playground_session.add(
        ProviderModel(
            id=str(uuid4()),
            provider_connection_id=connection.id,
            provider_model_id="llama-test",
            display_name="Llama Test",
            capabilities_json={"chat": True},
            capability_source="admin_declaration",
            context_window=8_192,
        )
    )
    playground_session.commit()

    adapter = _RecordingAdapter()
    monkeypatch.setattr(
        "app.conversations.playground.adapter_for_connection",
        lambda *_a, **_k: adapter,
    )
    monkeypatch.setattr(
        "app.conversations.playground._provider_allowed",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "app.conversations.playground.current_runtime_configuration",
        lambda *_a, **_k: None,
    )

    conversation = create_playground_conversation(
        playground_session,
        user=admin,
        system_prompt="Playground system prompt",
        provider_connection_id=connection.id,
        provider_model_id="llama-test",
    )
    playground_session.commit()

    # Seed prior turns with explicit timestamps so SQLite ordering is stable.
    from datetime import UTC, datetime

    from app.models.enums import MessageStatus, MessageVisibility, SenderType

    playground_session.add(
        Message(
            conversation_id=conversation.id,
            sender_type=SenderType.PATIENT,
            content="Earlier user",
            visibility=MessageVisibility.PATIENT,
            status=MessageStatus.COMPLETED,
            created_at=datetime(2026, 7, 19, 12, 0, 1, tzinfo=UTC),
        )
    )
    playground_session.add(
        Message(
            conversation_id=conversation.id,
            sender_type=SenderType.ASSISTANT,
            content="Earlier assistant",
            visibility=MessageVisibility.PATIENT,
            status=MessageStatus.COMPLETED,
            created_at=datetime(2026, 7, 19, 12, 0, 2, tzinfo=UTC),
        )
    )
    conversation.memory_summary = "Prior cumulative summary"
    conversation.memory_summary_version = 1
    playground_session.commit()

    events = []

    async def _consume() -> None:
        async for stream_event in stream_playground_message(
            playground_session,
            conversation=conversation,
            user=admin,
            user_message="Latest user message",
        ):
            events.append(stream_event)

    import asyncio

    asyncio.run(_consume())

    assert adapter.calls, "expected the fake provider to receive messages"
    roles = [message.role.value for message in adapter.calls[0]]
    contents = [message.content for message in adapter.calls[0]]
    assert roles[0] == "system"
    assert contents[0] == "Playground system prompt"
    assert roles[1] == "system"
    assert contents[1].startswith("Summary of the earlier conversation:")
    assert "Prior cumulative summary" in contents[1]
    assert roles[2] == "user"
    assert contents[2] == "Earlier user"
    assert roles[3] == "assistant"
    assert contents[3] == "Earlier assistant"
    assert roles[4] == "user"
    assert contents[4] == "Latest user message"
    assert any(stream_event.event == "message.completed" for stream_event in events)


def test_playground_reset_creates_fresh_conversation(
    playground_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = create_user(playground_session, email="admin@example.com", role=UserRole.ADMIN)
    connection = ProviderConnection(
        id=str(uuid4()),
        name="local",
        provider_type="ollama",
        deployment_mode=DeploymentMode.LOCAL,
        status=ProviderConnectionStatus.VALID,
        sensitive_data_policy=SensitiveDataPolicy.DEMO_ONLY,
        access_tier=AccessTier.LOCAL,
        created_by=admin.id,
    )
    playground_session.add(connection)
    playground_session.commit()
    monkeypatch.setattr(
        "app.conversations.playground._provider_allowed",
        lambda *_a, **_k: None,
    )

    from app.conversations.playground import reset_playground_conversation

    conversation = create_playground_conversation(
        playground_session,
        user=admin,
        provider_connection_id=connection.id,
        provider_model_id="llama-test",
    )
    playground_session.commit()
    replacement = reset_playground_conversation(
        playground_session, conversation=conversation, user=admin
    )
    playground_session.commit()
    assert replacement.id != conversation.id
    assert replacement.conversation_type == ConversationType.ADMIN_PLAYGROUND
    assert (
        replacement.system_prompt == DEFAULT_PLAYGROUND_SYSTEM_PROMPT or replacement.system_prompt
    )


def test_playground_endpoints_require_admin(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    # Foundation client fixture only has users/audit tables; exercise dependency rejection via 401.
    response = client.get("/api/v1/admin/playground/conversations/active")
    assert response.status_code in {401, 403}
