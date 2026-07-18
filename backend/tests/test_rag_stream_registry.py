from __future__ import annotations

from app.rag.stream_registry import StreamRegistry


def test_registry_cancels_active_messages_and_cleans_up_conversation_membership() -> None:
    registry = StreamRegistry()
    first = registry.register(message_id="message-1", conversation_id="conversation-1")
    second = registry.register(message_id="message-2", conversation_id="conversation-1")

    assert registry.cancel_message("missing") is False
    assert registry.cancel_conversation("conversation-1") == 2
    assert first.is_set() is True
    assert second.is_set() is True

    registry.unregister(message_id="message-1", conversation_id="conversation-1")
    assert registry.cancel_conversation("conversation-1") == 1

    registry.unregister(message_id="message-2", conversation_id="conversation-1")
    assert registry.cancel_conversation("conversation-1") == 0
