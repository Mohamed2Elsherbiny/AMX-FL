"""Resumable run checkpoints and checkpoint storage ports for v3 P2."""
from __future__ import annotations

import asyncio
from typing import Any, Literal, Protocol

from pydantic import Field

from amxfl.coordination.contracts import AgentResult, FailureInfo, HandoffRecord
from amxfl.core.contracts import StrictModel, new_id
from amxfl.observability.tracing import canonical_hash
from amxfl.runtime.errors import CheckpointConsistencyError
from amxfl.runtime.execution import ActionRecord
from amxfl.runtime.lifecycle import LifecycleEvent, RunState
from amxfl.runtime.replay import RecordedActionOutput, RecordedAgentOutcome
from amxfl.runtime.workflow import WorkflowSpec
from amxfl.state.models import StateEnvelope


class StepCheckpoint(StrictModel):
    """Recorded completion of one workflow step."""

    step_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    attempts: int = Field(ge=1)
    result: AgentResult
    output: dict[str, Any] = Field(default_factory=dict)
    state_commit_ids: tuple[str, ...] = ()
    action_records: tuple[ActionRecord, ...] = ()


class ReconciliationItem(StrictModel):
    """Explicit item requiring host/policy resolution after an unknown outcome."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    item_id: str = Field(default_factory=lambda: new_id("recon"))
    run_id: str = Field(min_length=1)
    task_id: str | None = None
    kind: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    idempotency_key: str | None = None


class RunCheckpoint(StrictModel):
    """Immutable resumable checkpoint at a lifecycle/step boundary."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    checkpoint_id: str = Field(default_factory=lambda: new_id("ckpt"))
    run_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    workflow: WorkflowSpec
    workflow_hash: str = Field(min_length=1)
    initial_state_snapshots: tuple[StateEnvelope, ...] = ()
    recorded_outcomes: tuple[RecordedAgentOutcome, ...] = ()
    recorded_action_outputs: tuple[RecordedActionOutput, ...] = ()
    journal_seq: int = Field(ge=0)
    run_state: RunState
    next_step_index: int = Field(ge=0)
    completed_steps: tuple[StepCheckpoint, ...] = ()
    lifecycle_events: tuple[LifecycleEvent, ...] = ()
    handoffs: tuple[HandoffRecord, ...] = ()
    task_results: tuple[AgentResult, ...] = ()
    action_records: tuple[ActionRecord, ...] = ()
    tokens_used: int = Field(default=0, ge=0)
    tool_calls_used: int = Field(default=0, ge=0)
    output: dict[str, Any] | None = None
    failure: FailureInfo | None = None
    reconciliation_items: tuple[ReconciliationItem, ...] = ()

    def digest(self) -> str:
        payload = self.model_dump(mode="json")
        payload.pop("checkpoint_id", None)
        return canonical_hash(payload)


class CheckpointStore(Protocol):
    async def put(self, checkpoint: RunCheckpoint) -> RunCheckpoint: ...

    async def get(self, run_id: str, checkpoint_id: str) -> RunCheckpoint | None: ...

    async def latest(self, run_id: str) -> RunCheckpoint | None: ...

    async def list(self, run_id: str) -> tuple[RunCheckpoint, ...]: ...


class InMemoryCheckpointStore:
    """Copy-isolated append-style checkpoint store; latest is journal ordered."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._by_run: dict[str, list[RunCheckpoint]] = {}

    async def put(self, checkpoint: RunCheckpoint) -> RunCheckpoint:
        async with self._lock:
            stored_list = self._by_run.setdefault(checkpoint.run_id, [])
            for existing in stored_list:
                if existing.checkpoint_id == checkpoint.checkpoint_id:
                    if existing.digest() != checkpoint.digest():
                        raise CheckpointConsistencyError(
                            "Checkpoint id reused with conflicting content",
                            details={"checkpoint_id": checkpoint.checkpoint_id},
                        )
                    return existing.model_copy(deep=True)
            stored_list.append(checkpoint.model_copy(deep=True))
            return checkpoint.model_copy(deep=True)

    async def get(self, run_id: str, checkpoint_id: str) -> RunCheckpoint | None:
        async with self._lock:
            for checkpoint in self._by_run.get(run_id, ()):
                if checkpoint.checkpoint_id == checkpoint_id:
                    return checkpoint.model_copy(deep=True)
            return None

    async def latest(self, run_id: str) -> RunCheckpoint | None:
        async with self._lock:
            items = self._by_run.get(run_id)
            if not items:
                return None
            return max(items, key=lambda item: item.journal_seq).model_copy(deep=True)

    async def list(self, run_id: str) -> tuple[RunCheckpoint, ...]:
        async with self._lock:
            return tuple(
                item.model_copy(deep=True) for item in self._by_run.get(run_id, ())
            )


__all__ = [
    "CheckpointStore",
    "InMemoryCheckpointStore",
    "ReconciliationItem",
    "RunCheckpoint",
    "StepCheckpoint",
]
