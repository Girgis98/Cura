"""Tests for shared token-aware conversation memory."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from app.conversations.memory import (
    ConversationMemoryError,
    ConversationMemoryManager,
    MemorySettings,
    ModelConfig,
    build_summarization_prompt,
)
from app.models.domain import Conversation, Message
from app.models.enums import (
    ConversationType,
    MessageStatus,
    MessageVisibility,
    SenderType,
)
from app.models.user import User, UserRole, UserStatus
from app.providers.base import ChatMessageRole
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


def _id() -> str:
    return str(uuid4())


@dataclass
class _FakeSummarizer:
    calls: list[list[str]] = field(default_factory=list)
    fail: bool = False
    summary_text: str = "Cumulative memory of prior turns."

    async def __call__(self, _prompt_version: str, messages) -> str:
        if self.fail:
            raise RuntimeError("summarizer unavailable")
        self.calls.append([message.content for message in messages])
        return self.summary_text


@pytest.fixture()
def memory_session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_now(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        dbapi_connection.create_function("now", 0, lambda: "2026-07-19 12:00:00")

    User.__table__.create(engine)
    Conversation.__table__.create(engine)
    Message.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    user = User(
        id=_id(),
        email="admin@example.com",
        display_name="Admin",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        password_hash="x",
    )
    session.add(user)
    session.commit()
    yield session
    session.close()
    engine.dispose()


def _conversation(session: Session, *, user_id: str) -> Conversation:
    conversation = Conversation(
        id=_id(),
        user_id=user_id,
        knowledge_base_id=None,
        conversation_type=ConversationType.ADMIN_PLAYGROUND,
        system_prompt="You are a test assistant.",
    )
    session.add(conversation)
    session.flush()
    return conversation


def _add_turn(
    session: Session,
    conversation: Conversation,
    *,
    sender: SenderType,
    content: str,
) -> Message:
    from datetime import UTC, datetime, timedelta

    global _COUNTER
    _COUNTER["n"] += 1
    message = Message(
        id=_id(),
        conversation_id=conversation.id,
        sender_type=sender,
        sender_id=None,
        visibility=MessageVisibility.PATIENT,
        content=content,
        status=MessageStatus.COMPLETED,
        created_at=datetime(2026, 7, 19, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=_COUNTER["n"]),
    )
    session.add(message)
    session.flush()
    return message


_COUNTER = {"n": 0}


def _run(coro):
    return asyncio.run(coro)


def test_short_conversation_keeps_structured_order_without_summarization(
    memory_session: Session,
) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    _add_turn(memory_session, conversation, sender=SenderType.PATIENT, content="Hello")
    _add_turn(memory_session, conversation, sender=SenderType.ASSISTANT, content="Hi there")
    memory_session.commit()

    summarizer = _FakeSummarizer()
    manager = ConversationMemoryManager(
        memory_session,
        settings=MemorySettings(
            enabled=True,
            context_usage_threshold=0.85,
            reserved_output_tokens=100,
            minimum_recent_messages_to_keep=6,
            summary_max_tokens=500,
            fallback_context_window=8_000,
        ),
    )
    prepared = _run(
        manager.build_context(
            conversation=conversation,
            system_prompt="System instructions",
            new_user_message="How are you?",
            model_config=ModelConfig(
                provider="ollama",
                model_id="test",
                context_window_tokens=8_000,
                reserved_output_tokens=100,
            ),
            summarize=summarizer,
            exclude_trailing_user_message=False,
        )
    )

    assert summarizer.calls == []
    assert prepared.summarization_performed is False
    assert [message.role for message in prepared.messages] == [
        ChatMessageRole.SYSTEM,
        ChatMessageRole.USER,
        ChatMessageRole.ASSISTANT,
        ChatMessageRole.USER,
    ]
    assert prepared.messages[0].content == "System instructions"
    assert prepared.messages[-1].content == "How are you?"
    assert prepared.conversation_summary is None


def test_long_conversation_triggers_summarization_and_keeps_recent_verbatim(
    memory_session: Session,
) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    for index in range(10):
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.PATIENT,
            content=f"User fact {index} " + ("alpha " * 40),
        )
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.ASSISTANT,
            content=f"Assistant reply {index} " + ("beta " * 40),
        )
    memory_session.commit()

    summarizer = _FakeSummarizer(summary_text="Summary v1 with goals and facts.")
    manager = ConversationMemoryManager(
        memory_session,
        settings=MemorySettings(
            enabled=True,
            context_usage_threshold=0.5,
            reserved_output_tokens=200,
            minimum_recent_messages_to_keep=4,
            summary_max_tokens=500,
            fallback_context_window=1_200,
        ),
    )
    prepared = _run(
        manager.build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="Latest question",
            model_config=ModelConfig(
                provider="ollama",
                model_id="tiny",
                context_window_tokens=1_200,
                reserved_output_tokens=200,
            ),
            summarize=summarizer,
            exclude_trailing_user_message=False,
        )
    )

    assert prepared.summarization_performed is True
    assert prepared.summarized_message_count > 0
    assert prepared.conversation_summary == "Summary v1 with goals and facts."
    assert prepared.messages[0].content == "System"
    assert prepared.messages[1].role is ChatMessageRole.SYSTEM
    assert prepared.messages[1].content.startswith("Summary of the earlier conversation:")
    assert prepared.messages[-1].content == "Latest question"
    # Recent verbatim turns remain after the summary system message.
    recent_roles = [message.role for message in prepared.messages[2:-1]]
    assert ChatMessageRole.USER in recent_roles
    assert ChatMessageRole.ASSISTANT in recent_roles
    assert conversation.memory_summary_version >= 1
    assert conversation.memory_summarized_through_message_id is not None


def test_recursive_summarization_updates_cumulative_summary(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    for index in range(16):
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.PATIENT,
            content=f"Goal {index}: " + ("detail " * 50),
        )
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.ASSISTANT,
            content=f"Decision {index}: " + ("answer " * 50),
        )
    memory_session.commit()

    call_count = {"n": 0}

    async def progressive_summarizer(_prompt_version: str, messages) -> str:
        call_count["n"] += 1
        return f"Cumulative summary pass {call_count['n']}"

    manager = ConversationMemoryManager(
        memory_session,
        settings=MemorySettings(
            enabled=True,
            context_usage_threshold=0.55,
            reserved_output_tokens=150,
            minimum_recent_messages_to_keep=4,
            summary_max_tokens=400,
            fallback_context_window=900,
        ),
    )
    prepared = _run(
        manager.build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="Continue",
            model_config=ModelConfig(
                provider="openai",
                model_id="gpt-test",
                context_window_tokens=900,
                reserved_output_tokens=150,
            ),
            summarize=progressive_summarizer,
            exclude_trailing_user_message=False,
        )
    )

    assert call_count["n"] >= 2
    assert prepared.summary_version == call_count["n"]
    assert prepared.conversation_summary == f"Cumulative summary pass {call_count['n']}"
    assert "Cumulative summary pass" in prepared.messages[1].content


def test_duplicate_summarization_is_prevented_by_message_pointer(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    first = _add_turn(memory_session, conversation, sender=SenderType.PATIENT, content="Old A")
    _add_turn(memory_session, conversation, sender=SenderType.ASSISTANT, content="Old B")
    for index in range(8):
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.PATIENT,
            content=f"Newer user {index} " + ("x " * 80),
        )
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.ASSISTANT,
            content=f"Newer assistant {index} " + ("y " * 80),
        )
    conversation.memory_summary = "Existing summary"
    conversation.memory_summarized_through_message_id = first.id
    conversation.memory_summary_version = 1
    memory_session.commit()

    summarizer = _FakeSummarizer(summary_text="Updated summary")
    manager = ConversationMemoryManager(
        memory_session,
        settings=MemorySettings(
            enabled=True,
            context_usage_threshold=0.55,
            reserved_output_tokens=200,
            minimum_recent_messages_to_keep=4,
            summary_max_tokens=400,
            fallback_context_window=1_200,
        ),
    )
    prepared = _run(
        manager.build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="Ask again",
            model_config=ModelConfig(
                provider="ollama",
                model_id="test",
                context_window_tokens=1_200,
                reserved_output_tokens=200,
            ),
            summarize=summarizer,
            exclude_trailing_user_message=False,
        )
    )
    assert prepared.summarization_performed is True
    # The already-summarized first message must not reappear in summarizer input.
    assert summarizer.calls
    joined = "\n".join(summarizer.calls[0])
    assert "Old A" not in joined


def test_different_context_windows_and_reserved_output(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    for index in range(6):
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.PATIENT,
            content=f"Msg {index} " + ("word " * 20),
        )
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.ASSISTANT,
            content=f"Ans {index} " + ("word " * 20),
        )
    memory_session.commit()

    summarizer = _FakeSummarizer()
    manager = ConversationMemoryManager(
        memory_session,
        settings=MemorySettings(
            enabled=True,
            context_usage_threshold=0.8,
            reserved_output_tokens=2_048,
            minimum_recent_messages_to_keep=4,
            summary_max_tokens=300,
            fallback_context_window=8_000,
        ),
    )

    large = _run(
        manager.build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="Q",
            model_config=ModelConfig(
                provider="x",
                model_id="large",
                context_window_tokens=32_000,
                reserved_output_tokens=2_048,
            ),
            summarize=summarizer,
            exclude_trailing_user_message=False,
        )
    )
    assert large.summarization_performed is False

    conversation.memory_summary = None
    conversation.memory_summarized_through_message_id = None
    conversation.memory_summary_version = 0
    memory_session.commit()
    small = _run(
        manager.build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="Q",
            model_config=ModelConfig(
                provider="x",
                model_id="small",
                context_window_tokens=600,
                reserved_output_tokens=200,
            ),
            summarize=summarizer,
            exclude_trailing_user_message=False,
        )
    )
    assert small.summarization_performed is True
    assert small.reserved_output_tokens == 200


def test_oversized_user_message_and_summarization_failure(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    memory_session.commit()
    manager = ConversationMemoryManager(
        memory_session,
        settings=MemorySettings(
            enabled=True,
            context_usage_threshold=0.8,
            reserved_output_tokens=100,
            minimum_recent_messages_to_keep=2,
            summary_max_tokens=200,
            fallback_context_window=500,
        ),
    )
    with pytest.raises(ConversationMemoryError) as oversized:
        _run(
            manager.build_context(
                conversation=conversation,
                system_prompt="System",
                new_user_message="huge " * 5_000,
                model_config=ModelConfig(
                    provider="x",
                    model_id="y",
                    context_window_tokens=500,
                    reserved_output_tokens=100,
                ),
                summarize=_FakeSummarizer(),
                exclude_trailing_user_message=False,
            )
        )
    assert oversized.value.code == "USER_MESSAGE_TOO_LARGE"

    for index in range(8):
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.PATIENT,
            content=f"u{index} " + ("z " * 40),
        )
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.ASSISTANT,
            content=f"a{index} " + ("z " * 40),
        )
    memory_session.commit()
    with pytest.raises(ConversationMemoryError) as failed:
        _run(
            manager.build_context(
                conversation=conversation,
                system_prompt="System",
                new_user_message="continue",
                model_config=ModelConfig(
                    provider="x",
                    model_id="y",
                    context_window_tokens=700,
                    reserved_output_tokens=100,
                ),
                summarize=_FakeSummarizer(fail=True),
                exclude_trailing_user_message=False,
            )
        )
    assert failed.value.code == "SUMMARIZATION_FAILED"


def test_concurrent_version_conflict(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    memory_session.commit()
    manager = ConversationMemoryManager(memory_session)
    with pytest.raises(ConversationMemoryError) as conflict:
        _run(
            manager.build_context(
                conversation=conversation,
                system_prompt="System",
                new_user_message="hello",
                model_config=ModelConfig(
                    provider="x",
                    model_id="y",
                    context_window_tokens=8_000,
                ),
                expected_version=999,
                exclude_trailing_user_message=False,
            )
        )
    assert conflict.value.code == "CONVERSATION_CONFLICT"


def test_summarization_prompt_preserves_required_guidance() -> None:
    prompt = build_summarization_prompt(
        existing_summary="Prior goals",
        messages_text="User: keep the dose at 5mg\nAssistant: Noted",
    )
    assert "user goals and intent" in prompt
    assert "assistant already gave" in prompt
    assert "raw JSON schemas" in prompt
    assert "Do not:" in prompt
    assert "Prior goals" in prompt
    assert "keep the dose at 5mg" in prompt


def test_history_includes_cleaned_assistant_replies_not_raw_json(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    _add_turn(memory_session, conversation, sender=SenderType.PATIENT, content="What is the dose?")
    _add_turn(
        memory_session,
        conversation,
        sender=SenderType.ASSISTANT,
        content=(
            '{"answer":"Take 5mg once daily with food.","citations":["S1"],'
            '"insufficient_evidence":false,"escalation_recommended":false,'
            '"escalation_reason":null,"safety_category":null}'
        ),
    )
    # Incomplete streaming rows must not enter memory.
    memory_session.add(
        Message(
            id=_id(),
            conversation_id=conversation.id,
            sender_type=SenderType.ASSISTANT,
            content='{"answer":"partial raw"',
            status=MessageStatus.STREAMING,
            visibility=MessageVisibility.PATIENT,
        )
    )
    memory_session.commit()

    prepared = _run(
        ConversationMemoryManager(memory_session).build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="And at night?",
            model_config=ModelConfig(
                provider="x",
                model_id="y",
                context_window_tokens=8_000,
            ),
            exclude_trailing_user_message=False,
        )
    )

    assert [message.role for message in prepared.messages] == [
        ChatMessageRole.SYSTEM,
        ChatMessageRole.USER,
        ChatMessageRole.ASSISTANT,
        ChatMessageRole.USER,
    ]
    assert prepared.messages[1].content == "What is the dose?"
    assert prepared.messages[2].content == "Take 5mg once daily with food."
    assert "citations" not in prepared.messages[2].content
    assert "insufficient_evidence" not in prepared.messages[2].content
    assert prepared.messages[3].content == "And at night?"


def test_summarization_input_includes_assistant_display_text(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    conversation = _conversation(memory_session, user_id=user.id)
    for index in range(8):
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.PATIENT,
            content=f"User topic {index} " + ("ask " * 40),
        )
        _add_turn(
            memory_session,
            conversation,
            sender=SenderType.ASSISTANT,
            content=(
                '{"answer":"Assistant conclusion '
                + str(index)
                + " "
                + ("reply " * 40)
                + '","citations":["S1"],"insufficient_evidence":false}'
            ),
        )
    memory_session.commit()

    summarizer = _FakeSummarizer(summary_text="Summary covering user and assistant turns.")
    prepared = _run(
        ConversationMemoryManager(
            memory_session,
            settings=MemorySettings(
                enabled=True,
                context_usage_threshold=0.55,
                reserved_output_tokens=150,
                minimum_recent_messages_to_keep=4,
                summary_max_tokens=400,
                fallback_context_window=900,
            ),
        ).build_context(
            conversation=conversation,
            system_prompt="System",
            new_user_message="Continue",
            model_config=ModelConfig(
                provider="x",
                model_id="y",
                context_window_tokens=900,
                reserved_output_tokens=150,
            ),
            summarize=summarizer,
            exclude_trailing_user_message=False,
        )
    )

    assert prepared.summarization_performed is True
    assert summarizer.calls
    joined = "\n".join(summarizer.calls[0])
    assert "User:" in joined
    assert "Assistant:" in joined
    assert "Assistant conclusion" in joined
    assert "insufficient_evidence" not in joined
    assert '"citations"' not in joined


def test_extract_displayed_assistant_text_handles_fenced_json() -> None:
    from app.conversations.memory import extract_displayed_assistant_text

    raw = '```json\n{"answer":"Visible reply [S1].","citations":["S1"]}\n```'
    assert extract_displayed_assistant_text(raw) == "Visible reply [S1]."


def test_patient_and_playground_share_memory_manager(memory_session: Session) -> None:
    user = memory_session.query(User).one()
    playground = _conversation(memory_session, user_id=user.id)
    patient = Conversation(
        id=_id(),
        user_id=user.id,
        knowledge_base_id=None,
        conversation_type=ConversationType.PATIENT,
    )
    memory_session.add(patient)
    memory_session.flush()
    for conversation in (playground, patient):
        _add_turn(memory_session, conversation, sender=SenderType.PATIENT, content="Question")
        _add_turn(memory_session, conversation, sender=SenderType.ASSISTANT, content="Answer")
    memory_session.commit()

    manager = ConversationMemoryManager(memory_session)
    for conversation in (playground, patient):
        prepared = _run(
            manager.build_context(
                conversation=conversation,
                system_prompt="Shared system",
                new_user_message="Follow-up",
                model_config=ModelConfig(
                    provider="x",
                    model_id="y",
                    context_window_tokens=8_000,
                ),
                exclude_trailing_user_message=False,
            )
        )
        assert [message.role.value for message in prepared.messages] == [
            "system",
            "user",
            "assistant",
            "user",
        ]
