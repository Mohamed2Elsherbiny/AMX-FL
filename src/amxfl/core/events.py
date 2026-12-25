"""Typed event bus with explicit failure reporting (no silent swallowing)."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from amxfl.core.contracts import StrictModel, new_id, utcnow


class EventType(StrEnum):
    SESSION_CREATED = "session_created"
    TURN_RECEIVED = "turn_received"
    EVIDENCE_RETRIEVED = "evidence_retrieved"
    RETRIEVAL_FAILED = "retrieval_failed"
    AGENT_INVOKED = "agent_invoked"
    AGENT_COMPLETED = "agent_completed"
    AGENT_FAILED = "agent_failed"
    POLICY_EVALUATED = "policy_evaluated"
    INTERVENTION_SELECTED = "intervention_selected"
    RESPONSE_VALIDATED = "response_validated"
    RESPONSE_REJECTED = "response_rejected"
    RECOVERY_APPLIED = "recovery_applied"
    INTERVENTION_DELIVERED = "intervention_delivered"
    STATE_UPDATED = "state_updated"


class Event(StrictModel):
    event_id: str = Field(default_factory=lambda: new_id("evt"))
    type: EventType
    session_id: str | None = None
    trace_id: str | None = None
    source: str
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utcnow)


class EventPublishFailure(StrictModel):
    handler: str
    error_type: str
    message: str


class EventPublishReport(StrictModel):
    event_id: str
    delivered_count: int = Field(ge=0)
    failures: tuple[EventPublishFailure, ...] = ()


EventHandler = Callable[[Event], Awaitable[None]]


class EventBus:
    """Async publish/subscribe bus with deterministic handler ordering."""

    def __init__(self) -> None:
        self._subscribers: dict[EventType, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_type: EventType, handler: EventHandler) -> Callable[[], None]:
        handlers = self._subscribers[event_type]
        handlers.append(handler)

        def unsubscribe() -> None:
            if handler in handlers:
                handlers.remove(handler)

        return unsubscribe

    async def publish(self, event: Event) -> EventPublishReport:
        handlers = list(self._subscribers.get(event.type, ()))
        failures: list[EventPublishFailure] = []
        for handler in handlers:
            try:
                await handler(event)
            except Exception as exc:  # reported explicitly, never silently dropped
                failures.append(
                    EventPublishFailure(
                        handler=getattr(handler, "__qualname__", repr(handler)),
                        error_type=type(exc).__name__,
                        message=str(exc),
                    )
                )
        return EventPublishReport(
            event_id=event.event_id,
            delivered_count=len(handlers) - len(failures),
            failures=tuple(failures),
        )
