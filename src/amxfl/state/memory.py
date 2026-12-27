"""In-memory storage adapters for v3 snapshot and governed-content ports."""
from __future__ import annotations

import asyncio
import copy
from typing import Any, Protocol

from amxfl.observability.tracing import canonical_hash
from amxfl.state.errors import StateRevisionConflictError
from amxfl.state.models import StateEnvelope, StateScope


class SnapshotStore(Protocol):
    """Optimistic-concurrency snapshot storage port."""

    async def get(self, scope: StateScope, scope_id: str) -> StateEnvelope | None: ...

    async def put(
        self, envelope: StateEnvelope, *, expected_revision: int
    ) -> StateEnvelope: ...

    async def restore(self, envelope: StateEnvelope) -> None: ...

    async def list_all(self) -> tuple[StateEnvelope, ...]: ...


class InMemorySnapshotStore:
    """Copy-isolated in-memory snapshot store with revision preconditions."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._snapshots: dict[tuple[str, str], StateEnvelope] = {}

    async def get(self, scope: StateScope, scope_id: str) -> StateEnvelope | None:
        async with self._lock:
            envelope = self._snapshots.get((scope, scope_id))
            return envelope.model_copy(deep=True) if envelope is not None else None

    async def put(
        self, envelope: StateEnvelope, *, expected_revision: int
    ) -> StateEnvelope:
        async with self._lock:
            key = (envelope.scope, envelope.scope_id)
            current = self._snapshots.get(key)
            current_revision = current.revision if current is not None else 0
            if current_revision != expected_revision:
                raise StateRevisionConflictError(
                    "Snapshot revision does not match expected revision",
                    details={
                        "scope": envelope.scope,
                        "scope_id": envelope.scope_id,
                        "expected_revision": expected_revision,
                        "actual_revision": current_revision,
                    },
                )
            if envelope.revision != expected_revision + 1:
                raise StateRevisionConflictError(
                    "Snapshot revision must increment by exactly one",
                    details={
                        "expected_revision": expected_revision,
                        "new_revision": envelope.revision,
                    },
                )
            stored = envelope.model_copy(deep=True)
            self._snapshots[key] = stored
            return stored.model_copy(deep=True)

    async def restore(self, envelope: StateEnvelope) -> None:
        async with self._lock:
            self._snapshots[(envelope.scope, envelope.scope_id)] = envelope.model_copy(
                deep=True
            )

    async def list_all(self) -> tuple[StateEnvelope, ...]:
        async with self._lock:
            return tuple(
                self._snapshots[key].model_copy(deep=True)
                for key in sorted(self._snapshots)
            )


class ContentStore(Protocol):
    """Governed content storage separated from content-minimized journals."""

    async def put(self, payload: dict[str, Any]) -> str: ...

    async def get(self, content_id: str) -> dict[str, Any] | None: ...

    async def erase(self, content_id: str) -> bool: ...


class InMemoryContentStore:
    """Content-addressed payload store returning defensive copies."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._payloads: dict[str, dict[str, Any]] = {}

    async def put(self, payload: dict[str, Any]) -> str:
        content_id = canonical_hash(payload)
        async with self._lock:
            if content_id not in self._payloads:
                self._payloads[content_id] = copy.deepcopy(payload)
        return content_id

    async def get(self, content_id: str) -> dict[str, Any] | None:
        async with self._lock:
            payload = self._payloads.get(content_id)
            return copy.deepcopy(payload) if payload is not None else None

    async def erase(self, content_id: str) -> bool:
        async with self._lock:
            return self._payloads.pop(content_id, None) is not None


__all__ = [
    "ContentStore",
    "InMemoryContentStore",
    "InMemorySnapshotStore",
    "SnapshotStore",
]
