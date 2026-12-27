"""Append-only, hash-chained, content-minimized run/state journal."""
from __future__ import annotations

import asyncio
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic import Field

from amxfl.core.contracts import StrictModel, new_id, utcnow
from amxfl.observability.tracing import canonical_hash
from amxfl.runtime.errors import JournalDuplicateConflictError


class JournalEventType(StrEnum):
    RUN_TRANSITION = "run_transition"
    TASK_TRANSITION = "task_transition"
    TASK_DISPATCHED = "task_dispatched"
    TASK_RESULT_RECORDED = "task_result_recorded"
    HANDOFF_RECORDED = "handoff_recorded"
    STATE_COMMITTED = "state_committed"
    STATE_TOMBSTONED = "state_tombstoned"
    ACTION_REQUESTED = "action_requested"
    ACTION_AUTHORIZED = "action_authorized"
    ACTION_DENIED = "action_denied"
    ACTION_EXECUTED = "action_executed"
    ACTION_HELD = "action_held"
    RECOVERY_ACTION = "recovery_action"
    POLICY_DECISION = "policy_decision"
    FAULT_INJECTED = "fault_injected"
    CHECKPOINT_WRITTEN = "checkpoint_written"
    RUN_CANCELLED = "run_cancelled"


class JournalEventDraft(StrictModel):
    """Caller-supplied journal event before sequence/chain assignment."""

    schema_version: str = "1.0.0"
    event_id: str = Field(default_factory=lambda: new_id("jevt"))
    run_id: str = Field(min_length=1)
    event_type: JournalEventType
    actor: str = Field(default="system", min_length=1)
    occurred_at: datetime = Field(default_factory=utcnow)
    causation_id: str | None = None
    task_id: str | None = None
    step_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    scope: str | None = None
    scope_id: str | None = None
    revision: int | None = Field(default=None, ge=0)
    payload_hash: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)


class JournalEvent(JournalEventDraft):
    """Immutable stored journal event with monotonic sequence and hash chain."""

    seq: int = Field(ge=1)
    prev_hash: str | None = None
    event_hash: str = Field(min_length=1)


def compute_event_hash(
    draft: JournalEventDraft, *, seq: int, prev_hash: str | None
) -> str:
    payload = draft.model_dump(mode="json")
    payload["seq"] = seq
    payload["prev_hash"] = prev_hash
    return canonical_hash(payload)


class JournalPort(Protocol):
    async def append(self, draft: JournalEventDraft) -> JournalEvent: ...

    async def discard_last(self, run_id: str, event_id: str) -> bool: ...

    async def events(self, run_id: str) -> tuple[JournalEvent, ...]: ...

    async def get(self, run_id: str, event_id: str) -> JournalEvent | None: ...

    async def latest_seq(self, run_id: str) -> int: ...

    async def latest_event(self, run_id: str) -> JournalEvent | None: ...

    async def verify_chain(self, run_id: str) -> bool: ...


class InMemoryJournal:
    """Strictly ordered per-run journal with idempotency and hash-chain checks."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._events: dict[str, list[JournalEvent]] = {}
        self._by_id: dict[str, JournalEvent] = {}

    async def append(self, draft: JournalEventDraft) -> JournalEvent:
        async with self._lock:
            existing = self._by_id.get(draft.event_id)
            if existing is not None:
                if (
                    existing.run_id == draft.run_id
                    and existing.event_type == draft.event_type
                    and existing.payload_hash == draft.payload_hash
                ):
                    return existing
                raise JournalDuplicateConflictError(
                    "Journal event id reused with conflicting content",
                    details={"event_id": draft.event_id},
                )
            events = self._events.setdefault(draft.run_id, [])
            seq = len(events) + 1
            prev_hash = events[-1].event_hash if events else None
            event = JournalEvent(
                **draft.model_dump(),
                seq=seq,
                prev_hash=prev_hash,
                event_hash=compute_event_hash(draft, seq=seq, prev_hash=prev_hash),
            )
            events.append(event)
            self._by_id[event.event_id] = event
            return event

    async def discard_last(self, run_id: str, event_id: str) -> bool:
        """Transaction-abort helper for a just-appended state commit event."""
        async with self._lock:
            events = self._events.get(run_id)
            if not events or events[-1].event_id != event_id:
                return False
            removed = events.pop()
            self._by_id.pop(removed.event_id, None)
            return True

    async def events(self, run_id: str) -> tuple[JournalEvent, ...]:
        async with self._lock:
            return tuple(self._events.get(run_id, ()))

    async def get(self, run_id: str, event_id: str) -> JournalEvent | None:
        async with self._lock:
            event = self._by_id.get(event_id)
            if event is None or event.run_id != run_id:
                return None
            return event

    async def latest_seq(self, run_id: str) -> int:
        async with self._lock:
            events = self._events.get(run_id)
            return events[-1].seq if events else 0

    async def latest_event(self, run_id: str) -> JournalEvent | None:
        async with self._lock:
            events = self._events.get(run_id)
            return events[-1] if events else None

    async def verify_chain(self, run_id: str) -> bool:
        async with self._lock:
            events = tuple(self._events.get(run_id, ()))
        prev_hash: str | None = None
        for expected_seq, event in enumerate(events, start=1):
            if event.seq != expected_seq or event.prev_hash != prev_hash:
                return False
            draft = JournalEventDraft.model_validate(
                event.model_dump(exclude={"seq", "prev_hash", "event_hash"})
            )
            if event.event_hash != compute_event_hash(
                draft, seq=event.seq, prev_hash=prev_hash
            ):
                return False
            prev_hash = event.event_hash
        return True


__all__ = [
    "InMemoryJournal",
    "JournalEvent",
    "JournalEventDraft",
    "JournalEventType",
    "JournalPort",
    "compute_event_hash",
]
