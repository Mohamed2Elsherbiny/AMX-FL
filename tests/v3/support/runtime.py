"""Deterministic runtime helpers for v3 mock-agent tests."""
from __future__ import annotations


class DeterministicIdFactory:
    """Deterministic prefixed identifier source for reproducible scenarios."""

    def __init__(self, *, start: int = 0) -> None:
        self._counter = start

    def __call__(self, prefix: str = "id") -> str:
        self._counter += 1
        return f"{prefix}_{self._counter:04d}"


class FakeClock:
    """Manually advanced monotonic clock in milliseconds."""

    def __init__(self, *, start_ms: int = 0) -> None:
        self._ms = start_ms

    @property
    def monotonic_ms(self) -> int:
        return self._ms

    def advance(self, delta_ms: int) -> int:
        if delta_ms < 0:
            raise ValueError("FakeClock cannot move backwards")
        self._ms += delta_ms
        return self._ms


__all__ = ["DeterministicIdFactory", "FakeClock"]
