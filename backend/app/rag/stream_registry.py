"""In-process cancellation coordination for active RAG response streams.

The database remains the authoritative conversation ownership boundary.  This
small registry only lets an in-flight local provider stream observe an
explicit stop request or human-handoff cancellation promptly.
"""

from __future__ import annotations

import threading


class StreamRegistry:
    """Track cancellation events by message and conversation for one process."""

    def __init__(self) -> None:
        self._events: dict[str, threading.Event] = {}
        self._conversations: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    def register(self, *, message_id: str, conversation_id: str) -> threading.Event:
        event = threading.Event()
        with self._lock:
            self._events[message_id] = event
            self._conversations.setdefault(conversation_id, set()).add(message_id)
        return event

    def cancel_message(self, message_id: str) -> bool:
        with self._lock:
            event = self._events.get(message_id)
        if event is None:
            return False
        event.set()
        return True

    def cancel_conversation(self, conversation_id: str) -> int:
        with self._lock:
            message_ids = tuple(self._conversations.get(conversation_id, ()))
            events = [self._events[item] for item in message_ids if item in self._events]
        for event in events:
            event.set()
        return len(events)

    def unregister(self, *, message_id: str, conversation_id: str) -> None:
        with self._lock:
            self._events.pop(message_id, None)
            messages = self._conversations.get(conversation_id)
            if messages is not None:
                messages.discard(message_id)
                if not messages:
                    self._conversations.pop(conversation_id, None)


# The Compose deployment deliberately uses one backend process.  Routes retain
# a compatibility import from ``workflow`` while new RAG code can depend on
# this focused boundary directly.
stream_registry = StreamRegistry()
