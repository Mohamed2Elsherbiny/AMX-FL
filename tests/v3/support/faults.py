"""Deterministic seeded fault scheduling for v3 mock-agent tests."""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class FaultDecision:
    """One scheduled fault decision keyed by target and event index."""

    target: str
    event_index: int
    action: str


class DeterministicFaultInjector:
    """Explicit schedule or deterministic seed-derived fault decisions.

    Production code has no test branches; P2 runtime fault hooks are injected through
    ports. This helper is test-only and fail-closed (no scheduled action returns None).
    """

    def __init__(self, schedule: Mapping[tuple[str, int], str] | None = None) -> None:
        self._schedule = dict(schedule or {})

    @property
    def schedule(self) -> dict[tuple[str, int], str]:
        return dict(self._schedule)

    def action_for(self, *, target: str, event_index: int) -> str | None:
        return self._schedule.get((target, event_index))

    def should_fail(self, *, target: str, event_index: int) -> bool:
        return self.action_for(target=target, event_index=event_index) is not None

    @classmethod
    def from_seed(
        cls,
        *,
        seed: int,
        targets: Sequence[str],
        failure_rate: float,
        horizon: int = 32,
        action: str = "fault",
    ) -> DeterministicFaultInjector:
        if not 0.0 <= failure_rate <= 1.0:
            raise ValueError("failure_rate must be between 0 and 1")
        if horizon < 0:
            raise ValueError("horizon must be non-negative")
        schedule: dict[tuple[str, int], str] = {}
        for target in targets:
            for event_index in range(horizon):
                digest = hashlib.sha256(
                    f"{seed}:{target}:{event_index}".encode()
                ).digest()
                normalized = int.from_bytes(digest[:4], "big") / float(2**32)
                if normalized < failure_rate:
                    schedule[(target, event_index)] = action
        return cls(schedule)


__all__ = ["DeterministicFaultInjector", "FaultDecision"]
