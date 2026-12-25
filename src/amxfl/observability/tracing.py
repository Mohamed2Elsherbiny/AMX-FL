"""Decision trace schema, trace builder, and sinks."""
from __future__ import annotations

import hashlib
import json
from asyncio import Lock
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from amxfl.core.contracts import StrictModel, TokenUsage, new_id, utcnow


def _json_default(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return list(value)
    if hasattr(value, "value") and hasattr(value, "__class__"):
        return str(value.value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def canonical_hash(value: Any) -> str:
    """SHA-256 of canonical JSON representation (for payload hashing)."""
    payload = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


TraceKind = Literal[
    "state", "retrieval", "agent", "policy", "validation", "recovery", "delivery"
]


class TraceStep(StrictModel):
    step_id: str = Field(default_factory=lambda: new_id("step"))
    name: str
    kind: TraceKind
    status: Literal["ok", "failed", "skipped"]
    started_at: datetime = Field(default_factory=utcnow)
    ended_at: datetime | None = None
    attempt: int = Field(default=1, ge=1)
    agent_id: str | None = None
    agent_version: str | None = None
    provider: str | None = None
    model: str | None = None
    input_hash: str | None = None
    output_hash: str | None = None
    error_code: str | None = None
    usage: TokenUsage | None = None
    detail: str | None = None


class DecisionTrace(StrictModel):
    trace_id: str
    session_id: str
    turn_id: str
    engine_version: str
    policy_version: str
    taxonomy_version: str
    config_hash: str
    steps: tuple[TraceStep, ...] = ()
    selected_intervention_id: str | None = None
    validation_report_id: str | None = None
    outcome_status: Literal["completed", "no_intervention", "held", "failed"] | None = None
    created_at: datetime = Field(default_factory=utcnow)


class TraceSink(Protocol):
    async def write(self, trace: DecisionTrace) -> None: ...


class InMemoryTraceSink:
    def __init__(self) -> None:
        self.traces: list[DecisionTrace] = []
        self._lock = Lock()

    async def write(self, trace: DecisionTrace) -> None:
        async with self._lock:
            self.traces.append(trace)


class JsonlTraceSink:
    """Append-only JSONL sink for structured traces."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = Lock()

    async def write(self, trace: DecisionTrace) -> None:
        async with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(trace.model_dump_json() + "\n")


class TraceBuilder:
    def __init__(
        self,
        *,
        trace_id: str,
        session_id: str,
        turn_id: str,
        engine_version: str,
        policy_version: str,
        taxonomy_version: str,
        config_hash: str,
    ) -> None:
        self._trace = DecisionTrace(
            trace_id=trace_id,
            session_id=session_id,
            turn_id=turn_id,
            engine_version=engine_version,
            policy_version=policy_version,
            taxonomy_version=taxonomy_version,
            config_hash=config_hash,
        )

    @property
    def trace(self) -> DecisionTrace:
        return self._trace

    def add_step(
        self,
        *,
        name: str,
        kind: TraceKind,
        status: Literal["ok", "failed", "skipped"] = "ok",
        started_at: datetime | None = None,
        ended_at: datetime | None = None,
        attempt: int = 1,
        agent_id: str | None = None,
        agent_version: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        input_hash: str | None = None,
        output_hash: str | None = None,
        error_code: str | None = None,
        usage: TokenUsage | None = None,
        detail: str | None = None,
    ) -> TraceStep:
        now = utcnow()
        step = TraceStep(
            name=name,
            kind=kind,
            status=status,
            started_at=started_at or now,
            ended_at=ended_at or now,
            attempt=attempt,
            agent_id=agent_id,
            agent_version=agent_version,
            provider=provider,
            model=model,
            input_hash=input_hash,
            output_hash=output_hash,
            error_code=error_code,
            usage=usage,
            detail=detail,
        )
        self._trace = self._trace.model_copy(update={"steps": (*self._trace.steps, step)})
        return step

    def finish(
        self,
        *,
        outcome_status: Literal["completed", "no_intervention", "held", "failed"],
        selected_intervention_id: str | None = None,
        validation_report_id: str | None = None,
    ) -> DecisionTrace:
        self._trace = self._trace.model_copy(
            update={
                "outcome_status": outcome_status,
                "selected_intervention_id": selected_intervention_id,
                "validation_report_id": validation_report_id,
            }
        )
        return self._trace
