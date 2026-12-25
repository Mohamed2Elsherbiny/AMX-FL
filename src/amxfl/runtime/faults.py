"""Deterministic fault injection ports and schedules for the P2 runtime."""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Protocol

from pydantic import Field

from amxfl.core.contracts import StrictModel


class FaultPoint(StrEnum):
    BEFORE_DISPATCH = "before_dispatch"
    AFTER_DISPATCH = "after_dispatch"
    AFTER_AGENT_RESULT = "after_agent_result"
    BEFORE_STATE_COMMIT = "before_state_commit"
    AFTER_JOURNAL_APPEND = "after_journal_append"
    AFTER_STATE_COMMIT = "after_state_commit"
    JOURNAL_APPEND = "journal_append"
    CHECKPOINT_WRITE = "checkpoint_write"
    ACTION_EXECUTION = "action_execution"
    BEFORE_RESULT_DELIVERY = "before_result_delivery"
    CANCELLATION = "cancellation"
    POLICY_EVALUATION = "policy_evaluation"
    PROVIDER_RESPONSE = "provider_response"


class FaultAction(StrEnum):
    FAIL = "fail"
    CRASH = "crash"
    TIMEOUT = "timeout"
    CANCEL = "cancel"
    DUPLICATE_RESULT = "duplicate_result"


class FaultScheduleEntry(StrictModel):
    """One deterministic scheduled fault decision."""

    point: str = Field(min_length=1)
    event_index: int = Field(ge=0)
    action: str = Field(min_length=1)


class FaultInjector(Protocol):
    """Internal port checked at declared runtime boundaries."""

    def action_for(self, *, point: str, event_index: int) -> str | None: ...

    def next_action(self, point: str) -> tuple[str, int] | None: ...

    def schedule_entries(self) -> tuple[FaultScheduleEntry, ...]: ...

    def reset(self) -> None: ...


class NoFaultInjector:
    """Fail-closed production configuration: no injected faults."""

    def action_for(self, *, point: str, event_index: int) -> str | None:
        return None

    def next_action(self, point: str) -> tuple[str, int] | None:
        return None

    def schedule_entries(self) -> tuple[FaultScheduleEntry, ...]:
        return ()

    def reset(self) -> None:
        return None


class DeterministicFaultInjector:
    """Explicit or seed-derived fault schedule keyed by (point, event index)."""

    def __init__(
        self,
        schedule: Mapping[tuple[str, int], str] | None = None,
        *,
        entries: Sequence[FaultScheduleEntry] | None = None,
    ) -> None:
        self._schedule: dict[tuple[str, int], str] = {}
        if schedule is not None:
            self._schedule.update(
                {(str(point), int(index)): str(action) for (point, index), action in schedule.items()}
            )
        if entries is not None:
            for entry in entries:
                self._schedule[(entry.point, entry.event_index)] = entry.action
        self._counters: dict[str, int] = {}

    @property
    def schedule(self) -> dict[tuple[str, int], str]:
        return dict(self._schedule)

    def action_for(self, *, point: str, event_index: int) -> str | None:
        return self._schedule.get((point, event_index))

    def next_action(self, point: str) -> tuple[str, int] | None:
        index = self._counters.get(point, 0)
        self._counters[point] = index + 1
        action = self._schedule.get((point, index))
        if action is None:
            return None
        return action, index

    def schedule_entries(self) -> tuple[FaultScheduleEntry, ...]:
        return tuple(
            FaultScheduleEntry(point=point, event_index=index, action=action)
            for (point, index), action in sorted(self._schedule.items())
        )

    def reset(self) -> None:
        self._counters.clear()

    @classmethod
    def from_seed(
        cls,
        *,
        seed: int,
        points: Sequence[str],
        failure_rate: float,
        horizon: int = 32,
        action: str = FaultAction.FAIL.value,
    ) -> DeterministicFaultInjector:
        if not 0.0 <= failure_rate <= 1.0:
            raise ValueError("failure_rate must be between 0 and 1")
        if horizon < 0:
            raise ValueError("horizon must be non-negative")
        schedule: dict[tuple[str, int], str] = {}
        for point in points:
            for event_index in range(horizon):
                digest = hashlib.sha256(
                    f"{seed}:{point}:{event_index}".encode()
                ).digest()
                normalized = int.from_bytes(digest[:4], "big") / float(2**32)
                if normalized < failure_rate:
                    schedule[(point, event_index)] = action
        return cls(schedule)


__all__ = [
    "DeterministicFaultInjector",
    "FaultAction",
    "FaultInjector",
    "FaultPoint",
    "FaultScheduleEntry",
    "NoFaultInjector",
]
