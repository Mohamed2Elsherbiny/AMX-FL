"""Coordination tracing and run-result models for v3 P1."""
from __future__ import annotations

import asyncio
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from amxfl.coordination.contracts import (
    AgentResult,
    FailureInfo,
    HandoffRecord,
    ProtocolName,
    RunStatus,
)
from amxfl.coordination.protocols import ConflictRecord
from amxfl.core.contracts import StrictModel, new_id, utcnow


class TraceEventType(StrEnum):
    RUN_STARTED = "run_started"
    HANDOFF_VALIDATED = "handoff_validated"
    HANDOFF_REJECTED = "handoff_rejected"
    AGENT_FAILED = "agent_failed"
    RESULT_REJECTED = "result_rejected"
    STEP_COMPLETED = "step_completed"
    STEP_FAILED = "step_failed"
    REVIEW_CYCLE = "review_cycle"
    ESCALATION_TRIGGERED = "escalation_triggered"
    ESCALATION_SKIPPED = "escalation_skipped"
    CONFLICT_RESOLVED = "conflict_resolved"
    CONFLICT_UNRESOLVED = "conflict_unresolved"
    RUN_COMPLETED = "run_completed"
    RUN_FAILED = "run_failed"


class TraceEvent(StrictModel):
    """One content-minimized coordination trace event."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    event_id: str = Field(default_factory=lambda: new_id("tevt"))
    seq: int = Field(ge=1)
    run_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    protocol: ProtocolName
    event_type: TraceEventType
    step_id: str | None = None
    task_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    agent_id: str | None = None
    input_hash: str | None = None
    output_hash: str | None = None
    detail: str | None = None
    occurred_at: datetime = Field(default_factory=utcnow)


class CoordinationTrace(StrictModel):
    """Ordered coordination trace for one workflow run."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    trace_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    protocol: ProtocolName
    status: RunStatus | None = None
    events: tuple[TraceEvent, ...] = ()
    created_at: datetime = Field(default_factory=utcnow)


class CoordinationRunResult(StrictModel):
    """Result of executing one v3 coordination protocol."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    protocol: ProtocolName
    status: RunStatus
    output: dict[str, Any] | None = None
    failure: FailureInfo | None = None
    task_results: tuple[AgentResult, ...] = ()
    handoffs: tuple[HandoffRecord, ...] = ()
    conflicts: tuple[ConflictRecord, ...] = ()
    trace: CoordinationTrace


class TraceRecorder:
    """Async-safe monotonic trace event recorder."""

    def __init__(
        self,
        *,
        trace_id: str = "",
        run_id: str,
        protocol: ProtocolName,
    ) -> None:
        self.trace_id = trace_id or new_id("trace")
        self.run_id = run_id
        self.protocol = protocol
        self._events: list[TraceEvent] = []
        self._seq = 0
        self._lock = asyncio.Lock()

    async def record(
        self,
        event_type: TraceEventType,
        *,
        step_id: str | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
        agent_id: str | None = None,
        input_hash: str | None = None,
        output_hash: str | None = None,
        detail: str | None = None,
    ) -> TraceEvent:
        async with self._lock:
            self._seq += 1
            event = TraceEvent(
                seq=self._seq,
                run_id=self.run_id,
                trace_id=self.trace_id,
                protocol=self.protocol,
                event_type=event_type,
                step_id=step_id,
                task_id=task_id,
                attempt=attempt,
                agent_id=agent_id,
                input_hash=input_hash,
                output_hash=output_hash,
                detail=detail,
            )
            self._events.append(event)
            return event

    def snapshot(self, *, status: RunStatus) -> CoordinationTrace:
        return CoordinationTrace(
            trace_id=self.trace_id,
            run_id=self.run_id,
            protocol=self.protocol,
            status=status,
            events=tuple(self._events),
        )
