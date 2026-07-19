from __future__ import annotations

from datetime import datetime

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.domain import Conversation, DocumentChunk, Message, MessageCitation
from app.models.enums import ConversationType, MessageVisibility, SenderType
from app.models.user import User
from app.schemas.conversations import (
    CitationPublic,
    ConversationAgentPublic,
    ConversationPublic,
    MessagePublic,
    SafetyOutcomePublic,
)


class ConversationNotFoundError(LookupError):
    """The requested conversation is unavailable to the current actor."""


class ConversationAccessError(PermissionError):
    """An authenticated actor does not own the requested conversation."""


def create_conversation(session: Session, *, user: User, knowledge_base_id: str) -> Conversation:
    conversation = Conversation(
        user_id=user.id,
        knowledge_base_id=knowledge_base_id,
        conversation_type=ConversationType.PATIENT,
    )
    session.add(conversation)
    session.flush()
    return conversation


def list_patient_conversations(
    session: Session, *, user_id: str, limit: int = 100
) -> list[Conversation]:
    return list(
        session.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.conversation_type == ConversationType.PATIENT,
            )
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
        )
    )


def get_patient_conversation(
    session: Session, *, conversation_id: str, user_id: str
) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise ConversationNotFoundError
    if conversation.user_id != user_id:
        raise ConversationAccessError
    return conversation


def get_conversation(session: Session, *, conversation_id: str) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise ConversationNotFoundError
    return conversation


def create_patient_message(
    session: Session, *, conversation: Conversation, user: User, content: str
) -> Message:
    message = Message(
        conversation_id=conversation.id,
        sender_type=SenderType.PATIENT,
        sender_id=user.id,
        content=content,
    )
    session.add(message)
    session.flush()
    return message


def visible_messages(
    session: Session,
    *,
    conversation: Conversation,
    include_internal: bool,
    limit: int = 100,
    before: datetime | None = None,
) -> tuple[list[Message], str | None]:
    statement = select(Message).where(Message.conversation_id == conversation.id)
    if not include_internal:
        statement = statement.where(Message.visibility == MessageVisibility.PATIENT)
    if before is not None:
        statement = statement.where(Message.created_at < before)
    rows = list(
        session.scalars(
            statement.order_by(desc(Message.created_at), desc(Message.id)).limit(limit + 1)
        )
    )
    next_cursor = rows[-1].created_at.isoformat() if len(rows) > limit else None
    return list(reversed(rows[:limit])), next_cursor


def conversation_public(session: Session, conversation: Conversation) -> ConversationPublic:
    assigned_agent = (
        session.get(User, conversation.assigned_agent_id)
        if conversation.assigned_agent_id
        else None
    )
    if conversation.knowledge_base_id is None:
        raise ConversationAccessError("Patient conversations require a knowledge base")
    return ConversationPublic(
        id=conversation.id,
        knowledge_base_id=conversation.knowledge_base_id,
        state=conversation.state.value.upper(),
        assigned_agent=(
            ConversationAgentPublic(id=assigned_agent.id, display_name=assigned_agent.display_name)
            if assigned_agent
            else None
        ),
        handoff_reason=conversation.handoff_reason,
        safety_level=conversation.safety_level.value,
        runtime_configuration_version=conversation.runtime_configuration_version,
        version=conversation.version,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        closed_at=conversation.closed_at,
    )


def message_public(session: Session, message: Message) -> MessagePublic:
    sender = session.get(User, message.sender_id) if message.sender_id else None
    citations = list(
        session.scalars(
            select(MessageCitation)
            .where(MessageCitation.message_id == message.id)
            .order_by(MessageCitation.citation_order)
        )
    )
    public_citations: list[CitationPublic] = []
    for citation in citations:
        chunk = session.get(DocumentChunk, citation.chunk_id)
        # The citation stores an immutable human-readable snapshot. A deleted
        # chunk should not erase a past answer; it only hides the live preview.
        document_id = chunk.document_id if chunk is not None else "deleted"
        public_citations.append(
            CitationPublic(
                id=citation.source_id,
                chunk_id=citation.chunk_id,
                document_id=document_id,
                document_title=citation.document_title,
                document_version=citation.document_version,
                page_number=citation.page_number,
                page_end=citation.page_end,
                section_title=citation.section_title,
                excerpt=citation.excerpt,
            )
        )
    safety = (
        SafetyOutcomePublic(
            category=message.safety_category,
            urgency="urgent" if message.safety_category == "emergency" else "routine",
            escalation_recommended=message.escalation_recommended,
        )
        if message.safety_category or message.escalation_recommended
        else None
    )
    return MessagePublic(
        id=message.id,
        conversation_id=message.conversation_id,
        sender_type=message.sender_type.value,
        sender_name=sender.display_name if sender else None,
        content=message.content,
        status=message.status.value,
        citations=public_citations,
        evidence_label=message.evidence_label.value if message.evidence_label else None,
        response_kind=message.response_kind,
        insufficient_evidence=message.insufficient_evidence,
        safety=safety,
        provider=message.provider,
        requested_model=message.requested_model,
        actual_model=message.actual_model,
        runtime_configuration_version=message.runtime_configuration_version,
        retrieval_index_version=message.retrieval_index_version,
        trace_id=message.trace_id,
        created_at=message.created_at,
    )
