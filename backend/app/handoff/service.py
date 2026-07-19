from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.models.domain import Conversation, HandoffEvent, Message
from app.models.enums import (
    ActorType,
    ConversationState,
    MessageVisibility,
    SenderType,
)
from app.models.user import User, UserRole
from app.observability import application_stage_span
from app.observability.metrics import (
    observe_handoff_wait,
    record_handoff_request,
    set_handoff_active,
)


class HandoffTransitionError(ValueError):
    """A state-machine transition is unavailable in the current state."""


class HandoffConflictError(HandoffTransitionError):
    """The caller used a stale version or another agent won the claim race."""


def _actor_type(user: User | None) -> ActorType:
    if user is None:
        return ActorType.SYSTEM
    return ActorType(user.role.value)


def _event(
    session: Session,
    *,
    conversation: Conversation,
    previous_state: ConversationState | None,
    new_state: ConversationState,
    actor: User | None,
    reason: str | None,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> HandoffEvent:
    # Keep trace data deliberately narrower than the persisted audit event:
    # handoff state is useful operational metadata, while conversation, actor,
    # request, and reason identifiers are not exported to telemetry.
    with application_stage_span(
        "handoff.transition",
        attributes={"cura.handoff_state": new_state.value},
    ) as span:
        event = HandoffEvent(
            conversation_id=conversation.id,
            previous_state=previous_state,
            new_state=new_state,
            actor_id=actor.id if actor else None,
            actor_type=_actor_type(actor),
            reason=reason,
            request_id=request_id,
            trace_id=trace_id,
            version=conversation.version,
        )
        session.add(event)
        span.set_outcome("success")
    return event


def request_handoff(
    session: Session,
    *,
    conversation: Conversation,
    actor: User | None,
    reason: str,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> HandoffEvent:
    """Move an AI-owned conversation through auditable escalation into the queue."""

    if conversation.state == ConversationState.CLOSED:
        raise HandoffTransitionError("Closed conversations cannot be escalated")
    if conversation.state in {ConversationState.HUMAN_QUEUED, ConversationState.HUMAN_ACTIVE}:
        existing = session.scalar(
            text(
                "SELECT id FROM handoff_events WHERE conversation_id = :conversation_id "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"conversation_id": conversation.id},
        )
        if existing is not None:
            event = session.get(HandoffEvent, existing)
            if event is not None:
                return event
    if conversation.state not in {
        ConversationState.AI_ACTIVE,
        ConversationState.RETURN_TO_AI_REQUESTED,
        ConversationState.ESCALATION_REQUESTED,
    }:
        raise HandoffTransitionError("Conversation cannot be escalated from its current state")

    if conversation.state != ConversationState.ESCALATION_REQUESTED:
        previous: ConversationState = conversation.state
        conversation.state = ConversationState.ESCALATION_REQUESTED
        conversation.handoff_reason = reason
        conversation.version += 1
        _event(
            session,
            conversation=conversation,
            previous_state=previous,
            new_state=ConversationState.ESCALATION_REQUESTED,
            actor=actor,
            reason=reason,
            request_id=request_id,
            trace_id=trace_id,
        )

    previous = ConversationState(conversation.state)
    conversation.state = ConversationState.HUMAN_QUEUED
    conversation.assigned_agent_id = None
    conversation.version += 1
    queued_event = _event(
        session,
        conversation=conversation,
        previous_state=previous,
        new_state=ConversationState.HUMAN_QUEUED,
        actor=actor,
        reason=reason,
        request_id=request_id,
        trace_id=trace_id,
    )
    record_audit_event(
        session,
        action="conversation.handoff_requested",
        resource_type="conversation",
        resource_id=conversation.id,
        actor_id=actor.id if actor else None,
        request_id=request_id,
        trace_id=trace_id,
        metadata={"reason_category": reason[:80]},
    )
    record_handoff_request(reason=reason)
    session.flush()
    return queued_event


def claim_conversation(
    session: Session,
    *,
    conversation_id: str,
    agent: User,
    expected_version: int,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> tuple[Conversation, HandoffEvent]:
    """Atomically claim an unassigned queued conversation exactly once."""

    if agent.role not in {UserRole.AGENT, UserRole.ADMIN}:
        raise HandoffTransitionError("Only a human agent may claim a conversation")
    row = session.execute(
        text(
            """
            UPDATE conversations
            SET assigned_agent_id = :agent_id,
                state = 'human_active',
                version = version + 1,
                updated_at = NOW()
            WHERE id = :conversation_id
              AND state = 'human_queued'
              AND assigned_agent_id IS NULL
              AND version = :expected_version
            RETURNING id
            """
        ),
        {
            "agent_id": agent.id,
            "conversation_id": conversation_id,
            "expected_version": expected_version,
        },
    ).first()
    if row is None:
        raise HandoffConflictError("Conversation was claimed or changed by another actor")
    session.expire_all()
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:  # pragma: no cover - constrained by the UPDATE predicate
        raise HandoffConflictError("Conversation is unavailable")
    event = _event(
        session,
        conversation=conversation,
        previous_state=ConversationState.HUMAN_QUEUED,
        new_state=ConversationState.HUMAN_ACTIVE,
        actor=agent,
        reason="agent_claimed",
        request_id=request_id,
        trace_id=trace_id,
    )
    record_audit_event(
        session,
        action="conversation.claimed",
        resource_type="conversation",
        resource_id=conversation.id,
        actor_id=agent.id,
        request_id=request_id,
        trace_id=trace_id,
    )
    wait_started = session.scalar(
        select(HandoffEvent.created_at)
        .where(
            HandoffEvent.conversation_id == conversation.id,
            HandoffEvent.new_state == ConversationState.HUMAN_QUEUED,
        )
        .order_by(HandoffEvent.created_at.desc())
        .limit(1)
    )
    if wait_started is not None:
        # SQLite returns ``DateTime(timezone=True)`` values as naive objects
        # while PostgreSQL returns aware UTC timestamps.  Normalize both
        # representations before measuring the queue wait so the atomic claim
        # path behaves consistently in unit and production databases.
        if wait_started.tzinfo is None:
            wait_started = wait_started.replace(tzinfo=UTC)
        observe_handoff_wait(
            duration_seconds=max(0.0, (datetime.now(UTC) - wait_started).total_seconds())
        )
    _refresh_handoff_active_metric(session)
    session.flush()
    return conversation, event


def create_agent_message(
    session: Session,
    *,
    conversation: Conversation,
    agent: User,
    content: str,
    internal: bool = False,
) -> Message:
    if (
        conversation.state != ConversationState.HUMAN_ACTIVE
        or conversation.assigned_agent_id != agent.id
    ):
        raise HandoffTransitionError("Only the assigned human agent can reply")
    message = Message(
        conversation_id=conversation.id,
        sender_type=SenderType.AGENT,
        sender_id=agent.id,
        visibility=MessageVisibility.INTERNAL if internal else MessageVisibility.PATIENT,
        content=content,
    )
    session.add(message)
    session.flush()
    return message


def continue_with_ai(
    session: Session,
    *,
    conversation: Conversation,
    patient: User,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> tuple[Conversation, HandoffEvent]:
    """Let a patient dismiss an unclaimed handoff and keep talking to the AI."""

    if conversation.user_id != patient.id:
        raise HandoffTransitionError("Only the conversation patient may continue with AI")
    if conversation.state not in {
        ConversationState.ESCALATION_REQUESTED,
        ConversationState.HUMAN_QUEUED,
    }:
        raise HandoffTransitionError(
            "AI can only be resumed before a representative claims the conversation"
        )
    if conversation.assigned_agent_id is not None:
        raise HandoffConflictError("A representative already owns this conversation")

    prior = ConversationState(conversation.state)
    conversation.state = ConversationState.AI_ACTIVE
    conversation.handoff_reason = None
    conversation.assigned_agent_id = None
    conversation.version += 1
    event = _event(
        session,
        conversation=conversation,
        previous_state=prior,
        new_state=ConversationState.AI_ACTIVE,
        actor=patient,
        reason="patient_continued_with_ai",
        request_id=request_id,
        trace_id=trace_id,
    )
    record_audit_event(
        session,
        action="conversation.patient_continued_with_ai",
        resource_type="conversation",
        resource_id=conversation.id,
        actor_id=patient.id,
        request_id=request_id,
        trace_id=trace_id,
        metadata={"previous_state": prior.value},
    )
    session.flush()
    return conversation, event


def return_to_ai(
    session: Session,
    *,
    conversation: Conversation,
    agent: User,
    expected_version: int,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> tuple[Conversation, HandoffEvent]:
    if (
        conversation.state != ConversationState.HUMAN_ACTIVE
        or conversation.assigned_agent_id != agent.id
        or conversation.version != expected_version
    ):
        raise HandoffConflictError("Conversation ownership or version changed")
    prior: ConversationState = conversation.state
    conversation.state = ConversationState.RETURN_TO_AI_REQUESTED
    conversation.version += 1
    _event(
        session,
        conversation=conversation,
        previous_state=prior,
        new_state=ConversationState.RETURN_TO_AI_REQUESTED,
        actor=agent,
        reason="agent_returned_to_ai",
        request_id=request_id,
        trace_id=trace_id,
    )
    conversation.summary_json = _refreshed_summary(session, conversation)
    conversation.assigned_agent_id = None
    prior = ConversationState(conversation.state)
    conversation.state = ConversationState.AI_ACTIVE
    conversation.version += 1
    event = _event(
        session,
        conversation=conversation,
        previous_state=prior,
        new_state=ConversationState.AI_ACTIVE,
        actor=agent,
        reason="ai_resumed",
        request_id=request_id,
        trace_id=trace_id,
    )
    record_audit_event(
        session,
        action="conversation.returned_to_ai",
        resource_type="conversation",
        resource_id=conversation.id,
        actor_id=agent.id,
        request_id=request_id,
        trace_id=trace_id,
    )
    _refresh_handoff_active_metric(session)
    session.flush()
    return conversation, event


def close_conversation(
    session: Session,
    *,
    conversation: Conversation,
    actor: User,
    expected_version: int,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> tuple[Conversation, HandoffEvent]:
    if conversation.version != expected_version or conversation.state == ConversationState.CLOSED:
        raise HandoffConflictError("Conversation ownership or version changed")
    if actor.role != UserRole.ADMIN and conversation.assigned_agent_id != actor.id:
        raise HandoffTransitionError("Only the assigned agent may close this conversation")
    prior = conversation.state
    conversation.state = ConversationState.CLOSED
    conversation.closed_at = datetime.now(UTC)
    conversation.version += 1
    event = _event(
        session,
        conversation=conversation,
        previous_state=prior,
        new_state=ConversationState.CLOSED,
        actor=actor,
        reason="closed",
        request_id=request_id,
        trace_id=trace_id,
    )
    record_audit_event(
        session,
        action="conversation.closed",
        resource_type="conversation",
        resource_id=conversation.id,
        actor_id=actor.id,
        request_id=request_id,
        trace_id=trace_id,
    )
    _refresh_handoff_active_metric(session)
    session.flush()
    return conversation, event


def _refreshed_summary(session: Session, conversation: Conversation) -> dict[str, object]:
    """Compact deterministic transfer context; never include internal notes."""

    rows = session.execute(
        text(
            "SELECT content FROM messages WHERE conversation_id = :conversation_id "
            "AND visibility = 'patient' ORDER BY created_at DESC LIMIT 8"
        ),
        {"conversation_id": conversation.id},
    ).all()
    messages = [str(row[0]) for row in rows]
    return {
        "user_goal": None,
        "relevant_facts": [],
        "questions_answered": [],
        "unresolved_questions": list(reversed(messages[-3:])),
        "safety_flags": [conversation.handoff_reason] if conversation.handoff_reason else [],
        "human_handoff_history": ["returned_to_ai"],
        "last_active_owner": "ai",
    }


def _refresh_handoff_active_metric(session: Session) -> None:
    count = session.scalar(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.state == ConversationState.HUMAN_ACTIVE)
    )
    set_handoff_active(count=int(count or 0))
