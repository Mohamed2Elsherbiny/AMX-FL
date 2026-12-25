"""Explicit run and task-attempt lifecycle state machines."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field

from amxfl.core.contracts import StrictModel, new_id, utcnow
from amxfl.runtime.errors import InvalidTransitionError


class RunState(StrEnum):
    CREATED = "created"
    VALIDATING = "validating"
    RUNNING = "running"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"
    HELD = "held"
    CANCELLED = "cancelled"


class TaskState(StrEnum):
    PENDING = "pending"
    READY = "ready"
    DISPATCHED = "dispatched"
    RUNNING = "running"
    SUBMITTED = "submitted"
    VALIDATING = "validating"
    RETRY_READY = "retry_ready"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    HELD = "held"


RUN_TRANSITIONS: dict[RunState, tuple[RunState, ...]] = {
    RunState.CREATED: (RunState.VALIDATING, RunState.FAILED, RunState.CANCELLED),
    RunState.VALIDATING: (
        RunState.RUNNING,
        RunState.FAILED,
        RunState.HELD,
        RunState.CANCELLED,
    ),
    RunState.RUNNING: (
        RunState.WAITING,
        RunState.COMPLETED,
        RunState.FAILED,
        RunState.HELD,
        RunState.CANCELLED,
    ),
    RunState.WAITING: (
        RunState.RUNNING,
        RunState.FAILED,
        RunState.HELD,
        RunState.CANCELLED,
    ),
    RunState.COMPLETED: (),
    RunState.FAILED: (),
    RunState.HELD: (),
    RunState.CANCELLED: (),
}

TASK_TRANSITIONS: dict[TaskState, tuple[TaskState, ...]] = {
    TaskState.PENDING: (TaskState.READY, TaskState.CANCELLED),
    TaskState.READY: (
        TaskState.DISPATCHED,
        TaskState.CANCELLED,
        TaskState.FAILED,
        TaskState.REJECTED,
    ),
    TaskState.DISPATCHED: (
        TaskState.RUNNING,
        TaskState.TIMED_OUT,
        TaskState.FAILED,
        TaskState.CANCELLED,
    ),
    TaskState.RUNNING: (
        TaskState.SUBMITTED,
        TaskState.TIMED_OUT,
        TaskState.FAILED,
        TaskState.CANCELLED,
    ),
    TaskState.SUBMITTED: (
        TaskState.VALIDATING,
        TaskState.FAILED,
        TaskState.CANCELLED,
    ),
    TaskState.VALIDATING: (
        TaskState.SUCCEEDED,
        TaskState.RETRY_READY,
        TaskState.REJECTED,
        TaskState.FAILED,
        TaskState.HELD,
        TaskState.CANCELLED,
    ),
    TaskState.RETRY_READY: (
        TaskState.READY,
        TaskState.FAILED,
        TaskState.HELD,
        TaskState.CANCELLED,
    ),
    TaskState.SUCCEEDED: (),
    TaskState.FAILED: (),
    TaskState.TIMED_OUT: (),
    TaskState.CANCELLED: (),
    TaskState.REJECTED: (),
    TaskState.HELD: (),
}

TERMINAL_RUN_STATES = frozenset(
    {RunState.COMPLETED, RunState.FAILED, RunState.HELD, RunState.CANCELLED}
)
TERMINAL_TASK_STATES = frozenset(
    {
        TaskState.SUCCEEDED,
        TaskState.FAILED,
        TaskState.TIMED_OUT,
        TaskState.CANCELLED,
        TaskState.REJECTED,
        TaskState.HELD,
    }
)


class LifecycleEvent(StrictModel):
    """Recorded run/task lifecycle transition."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    event_id: str = Field(default_factory=lambda: new_id("life"))
    run_id: str = Field(min_length=1)
    entity_type: Literal["run", "task"]
    entity_id: str = Field(min_length=1)
    from_state: str = Field(min_length=1)
    to_state: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    actor: str = Field(default="supervisor", min_length=1)
    task_id: str | None = None
    step_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    causation_id: str | None = None
    policy_version: str | None = None
    occurred_at: datetime = Field(default_factory=utcnow)


def validate_run_transition(from_state: RunState, to_state: RunState) -> None:
    if to_state not in RUN_TRANSITIONS[from_state]:
        raise InvalidTransitionError(
            f"Invalid run transition {from_state} -> {to_state}",
            details={"from_state": from_state.value, "to_state": to_state.value},
        )


def validate_task_transition(from_state: TaskState, to_state: TaskState) -> None:
    if to_state not in TASK_TRANSITIONS[from_state]:
        raise InvalidTransitionError(
            f"Invalid task transition {from_state} -> {to_state}",
            details={"from_state": from_state.value, "to_state": to_state.value},
        )


class RunLifecycle:
    """Mutable run lifecycle holder; invalid transitions leave state unchanged."""

    def __init__(self, *, run_id: str, state: RunState = RunState.CREATED) -> None:
        self.run_id = run_id
        self.state = state
        self.events: list[LifecycleEvent] = []

    def transition(
        self,
        to_state: RunState,
        *,
        reason: str,
        actor: str = "supervisor",
        causation_id: str | None = None,
        policy_version: str | None = None,
    ) -> LifecycleEvent:
        validate_run_transition(self.state, to_state)
        event = LifecycleEvent(
            run_id=self.run_id,
            entity_type="run",
            entity_id=self.run_id,
            from_state=self.state.value,
            to_state=to_state.value,
            reason=reason,
            actor=actor,
            causation_id=causation_id,
            policy_version=policy_version,
        )
        self.state = to_state
        self.events.append(event)
        return event


class TaskLifecycle:
    """Mutable task attempt lifecycle holder; invalid transitions fail closed."""

    def __init__(
        self,
        *,
        run_id: str,
        task_id: str,
        step_id: str | None = None,
        attempt: int = 1,
        state: TaskState = TaskState.PENDING,
    ) -> None:
        self.run_id = run_id
        self.task_id = task_id
        self.step_id = step_id
        self.attempt = attempt
        self.state = state
        self.events: list[LifecycleEvent] = []

    def transition(
        self,
        to_state: TaskState,
        *,
        reason: str,
        actor: str = "supervisor",
        causation_id: str | None = None,
        policy_version: str | None = None,
    ) -> LifecycleEvent:
        validate_task_transition(self.state, to_state)
        event = LifecycleEvent(
            run_id=self.run_id,
            entity_type="task",
            entity_id=self.task_id,
            from_state=self.state.value,
            to_state=to_state.value,
            reason=reason,
            actor=actor,
            task_id=self.task_id,
            step_id=self.step_id,
            attempt=self.attempt,
            causation_id=causation_id,
            policy_version=policy_version,
        )
        self.state = to_state
        self.events.append(event)
        return event


__all__ = [
    "RUN_TRANSITIONS",
    "TASK_TRANSITIONS",
    "TERMINAL_RUN_STATES",
    "TERMINAL_TASK_STATES",
    "LifecycleEvent",
    "RunLifecycle",
    "RunState",
    "TaskLifecycle",
    "TaskState",
    "validate_run_transition",
    "validate_task_transition",
]
