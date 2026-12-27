"""Typed runtime, lifecycle, execution, and fault errors for v3 P2."""
from __future__ import annotations

from amxfl.core.errors import AMXFLError


class RuntimeControlError(AMXFLError):
    code = "runtime_error"


class InvalidTransitionError(RuntimeControlError):
    code = "invalid_transition"


class JournalDuplicateConflictError(RuntimeControlError):
    code = "journal_duplicate_conflict"


class JournalCorruptionError(RuntimeControlError):
    code = "journal_corruption"


class CheckpointNotFoundError(RuntimeControlError):
    code = "checkpoint_not_found"


class CheckpointConsistencyError(RuntimeControlError):
    code = "checkpoint_consistency_failed"


class ExecutionError(RuntimeControlError):
    code = "execution_error"


class ExecutionTimeoutError(ExecutionError):
    code = "agent_timeout"


class ExecutionCancelledError(ExecutionError):
    code = "agent_cancelled"


class ActionError(RuntimeControlError):
    code = "action_error"


class ActionDeniedError(ActionError):
    code = "action_denied"


class ActionHeldError(ActionError):
    code = "action_held"


class StaleAttemptError(RuntimeControlError):
    code = "stale_attempt"


class ReplayMismatchError(RuntimeControlError):
    code = "replay_mismatch"


class CheckpointWriteError(RuntimeControlError):
    code = "checkpoint_write_failed"


class InjectedFaultError(RuntimeControlError):
    code = "injected_fault"

    def __init__(self, point: str, action: str, event_index: int) -> None:
        super().__init__(
            f"Injected fault {action!r} at {point!r} (event {event_index})",
            details={"point": point, "action": action, "event_index": event_index},
        )
        self.point = point
        self.action = action
        self.event_index = event_index


class SimulatedCrash(BaseException):
    """Test/runtime fault used to simulate a process crash at a boundary.

    Derives from BaseException so ordinary ``except Exception`` containment does not
    silently swallow it; callers simulating a crash catch it explicitly and resume from
    the latest checkpoint.
    """

    def __init__(self, point: str, event_index: int) -> None:
        super().__init__(f"Simulated crash at {point!r} (event {event_index})")
        self.point = point
        self.event_index = event_index


__all__ = [
    "ActionDeniedError",
    "ActionError",
    "ActionHeldError",
    "CheckpointConsistencyError",
    "CheckpointNotFoundError",
    "CheckpointWriteError",
    "ExecutionCancelledError",
    "ExecutionError",
    "ExecutionTimeoutError",
    "InjectedFaultError",
    "InvalidTransitionError",
    "JournalCorruptionError",
    "JournalDuplicateConflictError",
    "ReplayMismatchError",
    "RuntimeControlError",
    "SimulatedCrash",
    "StaleAttemptError",
]
