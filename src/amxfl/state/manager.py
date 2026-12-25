"""Sole authoritative commit path for revisioned, scoped v3 state."""
from __future__ import annotations

import asyncio
import copy
from collections.abc import Sequence
from typing import Any, Protocol, cast

from amxfl.core.contracts import Provenance
from amxfl.observability.tracing import canonical_hash
from amxfl.runtime.journal import (
    JournalEvent,
    JournalEventDraft,
    JournalEventType,
    JournalPort,
)
from amxfl.state.errors import (
    StateConsistencyError,
    StateError,
    StateRebuildError,
    StateRevisionConflictError,
    StateScopeError,
)
from amxfl.state.memory import ContentStore, SnapshotStore
from amxfl.state.models import (
    STATE_SCOPES,
    CommitResult,
    StateEnvelope,
    StateProposal,
    StateScope,
)


class StateCommitHooks(Protocol):
    """Optional fault/observability hooks around an atomic state commit."""

    async def before_commit(self, proposal: StateProposal) -> None: ...

    async def after_journal_append(
        self, proposal: StateProposal, event_id: str
    ) -> None: ...

    async def after_commit(
        self, proposal: StateProposal, snapshot: StateEnvelope
    ) -> None: ...


def _deep_merge(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


class StateManager:
    """Optimistic-concurrency State Manager with atomic journal+snapshot commits."""

    def __init__(
        self,
        *,
        snapshots: SnapshotStore,
        journal: JournalPort,
        content_store: ContentStore,
        hooks: StateCommitHooks | None = None,
        actor: str = "state_manager",
    ) -> None:
        self.snapshots = snapshots
        self.journal = journal
        self.content_store = content_store
        self.hooks = hooks
        self.actor = actor
        self._lock = asyncio.Lock()
        self._content_index: dict[tuple[str, str], list[str]] = {}

    async def get(self, scope: StateScope, scope_id: str) -> StateEnvelope | None:
        return await self.snapshots.get(scope, scope_id)

    async def list_snapshots(self) -> tuple[StateEnvelope, ...]:
        return await self.snapshots.list_all()

    async def _existing_commit(
        self, proposal: StateProposal
    ) -> CommitResult | None:
        """Return a prior commit for the same proposal id (idempotent resume)."""
        events = await self.journal.events(proposal.run_id)
        for event in reversed(events):
            if (
                event.event_type == JournalEventType.STATE_COMMITTED
                and event.details.get("proposal_id") == proposal.proposal_id
            ):
                snapshot = await self._envelope_from_event(event)
                return CommitResult(
                    snapshot=snapshot,
                    journal_event_id=event.event_id,
                    journal_seq=event.seq,
                    content_id=event.details.get("content_id"),
                )
        return None

    async def _envelope_from_event(self, event: JournalEvent) -> StateEnvelope:
        details = event.details
        scope = details.get("scope", event.scope)
        scope_id = details.get("scope_id", event.scope_id)
        if scope not in STATE_SCOPES or not isinstance(scope_id, str):
            raise StateRebuildError(
                "Journal state event lacks a valid scope target",
                details={"event_id": event.event_id},
            )
        if event.event_type == JournalEventType.STATE_TOMBSTONED:
            value: dict[str, Any] = {}
            tombstone = True
            content_id: str | None = None
        elif event.event_type == JournalEventType.STATE_COMMITTED:
            content_id = details.get("content_id")
            if not isinstance(content_id, str):
                raise StateRebuildError(
                    "STATE_COMMITTED event lacks content_id",
                    details={"event_id": event.event_id},
                )
            loaded = await self.content_store.get(content_id)
            if loaded is None:
                raise StateRebuildError(
                    "Governed content required for rebuild is unavailable",
                    details={"event_id": event.event_id, "content_id": content_id},
                )
            value = loaded
            tombstone = False
        else:
            raise StateRebuildError(
                "Event is not a state commit",
                details={"event_type": str(event.event_type)},
            )
        revision = details.get("revision")
        if not isinstance(revision, int):
            raise StateRebuildError(
                "State journal event lacks revision",
                details={"event_id": event.event_id},
            )
        provenance_payload = details.get("provenance")
        provenance = (
            Provenance.model_validate(provenance_payload)
            if isinstance(provenance_payload, dict)
            else None
        )
        return StateEnvelope(
            scope=cast(StateScope, scope),
            scope_id=scope_id,
            revision=revision,
            value=value,
            last_event_seq=event.seq,
            updated_at=event.occurred_at,
            provenance=provenance,
            tombstone=tombstone,
            content_id=content_id,
        )

    async def apply(self, proposal: StateProposal) -> CommitResult:
        """Validate scope/revision and atomically commit snapshot + journal event."""
        if proposal.scope not in STATE_SCOPES:
            raise StateScopeError(
                f"Unknown state scope {proposal.scope!r}",
                details={"scope": proposal.scope},
            )
        async with self._lock:
            existing = await self._existing_commit(proposal)
            if existing is not None:
                return existing

            current = await self.snapshots.get(proposal.scope, proposal.scope_id)
            current_revision = current.revision if current is not None else 0
            if current_revision != proposal.expected_revision:
                raise StateRevisionConflictError(
                    "Proposal expected_revision does not match authoritative snapshot",
                    details={
                        "scope": proposal.scope,
                        "scope_id": proposal.scope_id,
                        "expected_revision": proposal.expected_revision,
                        "actual_revision": current_revision,
                    },
                )
            if current is not None and current.tombstone:
                raise StateError(
                    "Cannot apply a normal proposal to a tombstoned state object",
                    details={
                        "scope": proposal.scope,
                        "scope_id": proposal.scope_id,
                    },
                )

            new_revision = current_revision + 1
            base_value = current.value if current is not None else {}
            new_value = _deep_merge(base_value, proposal.changes)
            content_id = await self.content_store.put(new_value)
            value_hash = canonical_hash(new_value)

            if self.hooks is not None:
                await self.hooks.before_commit(proposal)

            draft = JournalEventDraft(
                run_id=proposal.run_id,
                event_type=JournalEventType.STATE_COMMITTED,
                actor=proposal.actor,
                causation_id=proposal.causation_id,
                task_id=proposal.task_id,
                scope=proposal.scope,
                scope_id=proposal.scope_id,
                revision=new_revision,
                payload_hash=value_hash,
                details={
                    "proposal_id": proposal.proposal_id,
                    "previous_revision": current_revision,
                    "revision": new_revision,
                    "scope": proposal.scope,
                    "scope_id": proposal.scope_id,
                    "value_hash": value_hash,
                    "content_id": content_id,
                    "tombstone": False,
                    "provenance": proposal.provenance.model_dump(mode="json"),
                    "policy_decision_id": proposal.policy_decision_id,
                },
            )
            event = await self.journal.append(draft)
            try:
                if self.hooks is not None:
                    await self.hooks.after_journal_append(proposal, event.event_id)
                snapshot = StateEnvelope(
                    scope=proposal.scope,
                    scope_id=proposal.scope_id,
                    revision=new_revision,
                    value=new_value,
                    last_event_seq=event.seq,
                    updated_at=event.occurred_at,
                    provenance=proposal.provenance,
                    tombstone=False,
                    content_id=content_id,
                )
                stored = await self.snapshots.put(
                    snapshot, expected_revision=current_revision
                )
            except BaseException:
                await self.journal.discard_last(proposal.run_id, event.event_id)
                raise

            self._content_index.setdefault(
                (proposal.scope, proposal.scope_id), []
            ).append(content_id)
            if self.hooks is not None:
                await self.hooks.after_commit(proposal, stored)
            return CommitResult(
                snapshot=stored,
                journal_event_id=event.event_id,
                journal_seq=event.seq,
                content_id=content_id,
            )

    async def _content_ids_for(
        self, run_id: str, scope: StateScope, scope_id: str
    ) -> list[str]:
        """Collect all committed content ids for a state object from the journal."""
        found: list[str] = []
        for event in await self.journal.events(run_id):
            if event.event_type != JournalEventType.STATE_COMMITTED:
                continue
            if (
                event.details.get("scope", event.scope) != scope
                or event.details.get("scope_id", event.scope_id) != scope_id
            ):
                continue
            content_id = event.details.get("content_id")
            if isinstance(content_id, str):
                found.append(content_id)
        found.extend(self._content_index.get((scope, scope_id), []))
        return list(dict.fromkeys(found))

    async def erase(
        self,
        scope: StateScope,
        scope_id: str,
        *,
        run_id: str,
        task_id: str = "system",
        actor: str = "state_manager",
        reason: str = "erasure",
        causation_id: str | None = None,
    ) -> CommitResult:
        """Delete governed content and append a content-minimized tombstone."""
        if scope not in STATE_SCOPES:
            raise StateScopeError(
                f"Unknown state scope {scope!r}", details={"scope": scope}
            )
        async with self._lock:
            current = await self.snapshots.get(scope, scope_id)
            if current is None:
                raise StateError(
                    "Cannot erase state that does not exist",
                    details={"scope": scope, "scope_id": scope_id},
                )
            if current.tombstone:
                raise StateError(
                    "State is already tombstoned",
                    details={"scope": scope, "scope_id": scope_id},
                )
            new_revision = current.revision + 1
            tombstone_value: dict[str, Any] = {}
            tombstone_hash = canonical_hash(tombstone_value)
            provenance = Provenance(
                kind="system", source=actor, method="erasure_tombstone"
            )
            content_ids = await self._content_ids_for(run_id, scope, scope_id)
            if current.content_id is not None and current.content_id not in content_ids:
                content_ids.append(current.content_id)
            content_ids = [
                item
                for item in dict.fromkeys(content_ids)
                if isinstance(item, str)
            ]
            draft = JournalEventDraft(
                run_id=run_id,
                event_type=JournalEventType.STATE_TOMBSTONED,
                actor=actor,
                causation_id=causation_id,
                task_id=task_id,
                scope=scope,
                scope_id=scope_id,
                revision=new_revision,
                payload_hash=tombstone_hash,
                details={
                    "previous_revision": current.revision,
                    "revision": new_revision,
                    "scope": scope,
                    "scope_id": scope_id,
                    "tombstone": True,
                    "value_hash": tombstone_hash,
                    "erased_content_ids": content_ids,
                    "reason": reason,
                    "provenance": provenance.model_dump(mode="json"),
                },
            )
            event = await self.journal.append(draft)
            try:
                snapshot = StateEnvelope(
                    scope=scope,
                    scope_id=scope_id,
                    revision=new_revision,
                    value={},
                    last_event_seq=event.seq,
                    updated_at=event.occurred_at,
                    provenance=provenance,
                    tombstone=True,
                    content_id=None,
                )
                stored = await self.snapshots.put(
                    snapshot, expected_revision=current.revision
                )
            except BaseException:
                await self.journal.discard_last(run_id, event.event_id)
                raise
            for content_id in content_ids:
                await self.content_store.erase(content_id)
            self._content_index.pop((scope, scope_id), None)
            return CommitResult(
                snapshot=stored,
                journal_event_id=event.event_id,
                journal_seq=event.seq,
                content_id=None,
            )

    async def rebuild_snapshots(
        self,
        run_id: str,
        *,
        checkpoint_snapshots: Sequence[StateEnvelope] = (),
        checkpoint_seq: int = 0,
    ) -> tuple[StateEnvelope, ...]:
        """Rebuild affected snapshots from checkpoint snapshots + journal tail."""
        rebuilt: dict[str, StateEnvelope] = {
            snapshot.key: snapshot.model_copy(deep=True)
            for snapshot in checkpoint_snapshots
        }
        latest_events: dict[tuple[str, str], JournalEvent] = {}
        for event in await self.journal.events(run_id):
            if event.seq <= checkpoint_seq:
                continue
            if event.event_type not in (
                JournalEventType.STATE_COMMITTED,
                JournalEventType.STATE_TOMBSTONED,
            ):
                continue
            details = event.details
            scope = details.get("scope", event.scope)
            scope_id = details.get("scope_id", event.scope_id)
            if scope not in STATE_SCOPES or not isinstance(scope_id, str):
                raise StateRebuildError(
                    "Journal state event lacks a valid scope target",
                    details={"event_id": event.event_id},
                )
            latest_events[(scope, scope_id)] = event
        for event in latest_events.values():
            envelope = await self._envelope_from_event(event)
            rebuilt[envelope.key] = envelope
        return tuple(rebuilt[key] for key in sorted(rebuilt))

    async def verify_rebuild(
        self,
        run_id: str,
        *,
        checkpoint_snapshots: Sequence[StateEnvelope] = (),
        checkpoint_seq: int = 0,
    ) -> None:
        """Fail closed if rebuilt state does not match authoritative snapshots."""
        rebuilt = await self.rebuild_snapshots(
            run_id,
            checkpoint_snapshots=checkpoint_snapshots,
            checkpoint_seq=checkpoint_seq,
        )
        actual = {
            envelope.key: envelope for envelope in await self.snapshots.list_all()
        }
        mismatches: dict[str, dict[str, str | None]] = {}
        for envelope in rebuilt:
            candidate = actual.get(envelope.key)
            if candidate is None:
                mismatches[envelope.key] = {
                    "rebuilt": envelope.digest(),
                    "actual": None,
                }
            elif candidate.digest() != envelope.digest():
                mismatches[envelope.key] = {
                    "rebuilt": envelope.digest(),
                    "actual": candidate.digest(),
                }
        if mismatches:
            raise StateConsistencyError(
                "Rebuilt snapshots do not match authoritative snapshots",
                details={"mismatches": mismatches},
            )


__all__ = ["StateCommitHooks", "StateManager"]
