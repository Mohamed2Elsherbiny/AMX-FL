"""P2 state manager, journal, lifecycle, checkpoint, and context tests."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from amxfl.coordination import (
    Budget,
    PermittedScope,
    StepSpec,
    TaskContract,
)
from amxfl.core.contracts import Provenance
from amxfl.runtime import (
    CheckpointConsistencyError,
    DeterministicFaultInjector,
    FaultAction,
    FaultPoint,
    InMemoryCheckpointStore,
    InMemoryJournal,
    InvalidTransitionError,
    JournalDuplicateConflictError,
    JournalEventDraft,
    JournalEventType,
    RunCheckpoint,
    RunLifecycle,
    RunState,
    TaskLifecycle,
    TaskState,
    WorkflowSpec,
    compute_event_hash,
    validate_run_transition,
    validate_task_transition,
)
from amxfl.state import (
    ContextUnavailableError,
    InMemoryContentStore,
    InMemorySnapshotStore,
    ScopedContextBuilder,
    StateConsistencyError,
    StateContextAssembler,
    StateEnvelope,
    StateError,
    StateManager,
    StateProposal,
    StateRevisionConflictError,
)

SCOPE = PermittedScope(state_scopes=("session",), actions=("notify",))
BUDGET = Budget(deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=2)
AT = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def _provenance(method: str = "unit") -> Provenance:
    return Provenance(
        kind="observed",
        source="test",
        method=method,
        confidence=0.9,
        at=AT,
    )


def _proposal(
    *,
    proposal_id: str,
    run_id: str = "run_state",
    scope: str = "session",
    scope_id: str = "s1",
    expected_revision: int = 0,
    changes: dict[str, Any] | None = None,
) -> StateProposal:
    return StateProposal(
        proposal_id=proposal_id,
        run_id=run_id,
        task_id="task_state",
        scope=scope,  # type: ignore[arg-type]
        scope_id=scope_id,
        expected_revision=expected_revision,
        changes=changes if changes is not None else {"history": ["turn-1"]},
        provenance=_provenance(),
        actor="tester",
        causation_id="task_state",
    )


def _task(
    *,
    permitted_scope: PermittedScope = SCOPE,
    task_id: str = "task_ctx",
) -> TaskContract:
    return TaskContract(
        task_id=task_id,
        workflow_run_id="run_ctx",
        step_id="step_ctx",
        capability="draft",
        capability_version="1.0.0",
        input_contract="text.in.v1",
        output_contract="text.out.v1",
        structured_input={"text": "hello"},
        budget=BUDGET,
        permitted_scope=permitted_scope,
        trace_id="trace_ctx",
    )


def _workflow() -> WorkflowSpec:
    return WorkflowSpec(
        workflow_id="wf",
        workflow_version="1.0.0",
        steps=[
            StepSpec(
                step_id="draft",
                capability="draft",
                capability_version="1.0.0",
                input_contract="text.in.v1",
                output_contract="text.out.v1",
                structured_input={"text": "hello"},
                budget=BUDGET,
                permitted_scope=SCOPE,
            )
        ],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )


def _manager() -> tuple[
    StateManager, InMemorySnapshotStore, InMemoryJournal, InMemoryContentStore
]:
    snapshots = InMemorySnapshotStore()
    journal = InMemoryJournal()
    content_store = InMemoryContentStore()
    manager = StateManager(
        snapshots=snapshots,
        journal=journal,
        content_store=content_store,
    )
    return manager, snapshots, journal, content_store


async def test_state_manager_commits_merges_revisions_and_journals_minimal_metadata() -> None:
    manager, _, journal, content_store = _manager()
    first = await manager.apply(
        _proposal(
            proposal_id="prop_1",
            changes={
                "history": ["turn-1"],
                "pii": "secret-value",
                "nested": {"a": 1},
            },
        )
    )
    assert first.snapshot.revision == 1
    assert first.snapshot.value["pii"] == "secret-value"
    assert first.journal_seq == 1
    assert first.content_id is not None

    events = await journal.events("run_state")
    assert len(events) == 1
    event = events[0]
    assert event.event_type == JournalEventType.STATE_COMMITTED
    assert event.scope == "session"
    assert event.scope_id == "s1"
    assert event.revision == 1
    assert event.payload_hash != ""
    serialized = json.dumps(event.model_dump(mode="json"))
    assert "secret-value" not in serialized
    assert "turn-1" not in serialized
    assert await content_store.get(first.content_id) == first.snapshot.value

    # Same proposal id is idempotent by deterministic resume contract.
    replay = await manager.apply(
        _proposal(
            proposal_id="prop_1",
            changes={"history": ["ignored-on-idempotent-replay"]},
        )
    )
    assert replay.journal_event_id == first.journal_event_id
    assert replay.snapshot.digest() == first.snapshot.digest()
    assert await journal.latest_seq("run_state") == 1
    assert await manager.get("session", "s1") == first.snapshot

    second = await manager.apply(
        _proposal(
            proposal_id="prop_2",
            expected_revision=1,
            changes={"history": ["turn-1", "turn-2"], "nested": {"b": 2}},
        )
    )
    assert second.snapshot.revision == 2
    assert second.snapshot.value == {
        "history": ["turn-1", "turn-2"],
        "pii": "secret-value",
        "nested": {"a": 1, "b": 2},
    }
    assert await journal.verify_chain("run_state")

    # Optimistic concurrency rejects stale revisions without mutating anything.
    with pytest.raises(StateRevisionConflictError) as conflict:
        await manager.apply(
            _proposal(
                proposal_id="prop_stale",
                expected_revision=1,
                changes={"history": ["stale"]},
            )
        )
    assert conflict.value.code == "state_revision_conflict"
    assert await journal.latest_seq("run_state") == 2
    assert (await manager.get("session", "s1")).revision == 2  # type: ignore[union-attr]

    # Rebuild reproduces exact authoritative snapshots from checkpoint+journal.
    first_snapshot = first.snapshot
    rebuilt = await manager.rebuild_snapshots(
        "run_state",
        checkpoint_snapshots=(first_snapshot,),
        checkpoint_seq=first.journal_seq,
    )
    assert len(rebuilt) == 1
    assert rebuilt[0].digest() == second.snapshot.digest()
    await manager.verify_rebuild(
        "run_state",
        checkpoint_snapshots=(first_snapshot,),
        checkpoint_seq=first.journal_seq,
    )
    await manager.verify_rebuild("run_state")


async def test_state_manager_erasure_tombstones_and_rebuild_matches() -> None:
    manager, _, journal, content_store = _manager()
    first = await manager.apply(
        _proposal(proposal_id="prop_1", changes={"pii": "erase-me", "note": "keep-audit"})
    )
    assert first.content_id is not None
    assert await content_store.get(first.content_id) is not None

    tombstone = await manager.erase(
        "session",
        "s1",
        run_id="run_state",
        actor="privacy_controller",
        reason="gdpr_erasure",
        causation_id="erasure_request",
    )
    assert tombstone.snapshot.tombstone is True
    assert tombstone.snapshot.value == {}
    assert tombstone.snapshot.content_id is None
    assert tombstone.snapshot.revision == 2
    assert await content_store.get(first.content_id) is None

    events = await journal.events("run_state")
    assert [event.event_type for event in events] == [
        JournalEventType.STATE_COMMITTED,
        JournalEventType.STATE_TOMBSTONED,
    ]
    tombstone_event = events[-1]
    assert tombstone_event.details["tombstone"] is True
    assert tombstone_event.details["erased_content_ids"] == [first.content_id]
    serialized = json.dumps(tombstone_event.model_dump(mode="json"))
    assert "erase-me" not in serialized
    assert "keep-audit" not in serialized
    assert await journal.verify_chain("run_state")

    await manager.verify_rebuild("run_state")
    await manager.verify_rebuild(
        "run_state",
        checkpoint_snapshots=(first.snapshot,),
        checkpoint_seq=first.journal_seq,
    )

    # Tombstoned state fails closed for further normal proposals and erasure.
    with pytest.raises(StateError):
        await manager.apply(
            _proposal(
                proposal_id="prop_after_tombstone",
                expected_revision=2,
                changes={"history": ["late"]},
            )
        )
    with pytest.raises(StateError):
        await manager.erase("session", "s1", run_id="run_state")


async def test_state_manager_rolls_back_journal_when_snapshot_write_fails() -> None:
    class FailingSnapshotStore(InMemorySnapshotStore):
        fail = True

        async def put(
            self, envelope: StateEnvelope, *, expected_revision: int
        ) -> StateEnvelope:
            if self.fail:
                raise RuntimeError("snapshot store unavailable")
            return await super().put(envelope, expected_revision=expected_revision)

    snapshots = FailingSnapshotStore()
    journal = InMemoryJournal()
    content_store = InMemoryContentStore()
    manager = StateManager(
        snapshots=snapshots, journal=journal, content_store=content_store
    )

    with pytest.raises(RuntimeError):
        await manager.apply(_proposal(proposal_id="prop_1"))
    assert await journal.events("run_state") == ()
    assert await journal.latest_seq("run_state") == 0
    assert await snapshots.list_all() == ()
    assert await journal.verify_chain("run_state")

    snapshots.fail = False
    committed = await manager.apply(_proposal(proposal_id="prop_1"))
    assert committed.snapshot.revision == 1
    assert committed.journal_seq == 1
    assert await journal.verify_chain("run_state")


async def test_state_manager_rolls_back_journal_when_post_append_hook_fails() -> None:
    snapshots = InMemorySnapshotStore()
    journal = InMemoryJournal()
    content_store = InMemoryContentStore()
    attempts = {"count": 0}

    class FailingHooks:
        async def before_commit(self, proposal: StateProposal) -> None:
            return None

        async def after_journal_append(
            self, proposal: StateProposal, event_id: str
        ) -> None:
            attempts["count"] += 1
            raise RuntimeError("hook failure after journal append")

        async def after_commit(
            self, proposal: StateProposal, snapshot: StateEnvelope
        ) -> None:
            return None

    manager = StateManager(
        snapshots=snapshots,
        journal=journal,
        content_store=content_store,
        hooks=FailingHooks(),
    )
    with pytest.raises(RuntimeError):
        await manager.apply(_proposal(proposal_id="prop_hook"))
    assert attempts["count"] == 1
    assert await journal.events("run_state") == ()
    assert await snapshots.list_all() == ()
    assert await journal.verify_chain("run_state")

    plain = StateManager(
        snapshots=snapshots, journal=journal, content_store=content_store
    )
    committed = await plain.apply(_proposal(proposal_id="prop_hook"))
    assert committed.snapshot.revision == 1
    assert await journal.latest_seq("run_state") == 1


async def test_state_rebuild_detects_tampered_snapshot() -> None:
    manager, snapshots, _, _ = _manager()
    first = await manager.apply(_proposal(proposal_id="prop_1"))
    tampered = first.snapshot.model_copy(
        update={"value": {"history": ["tampered"]}}
    )
    await snapshots.restore(tampered)
    with pytest.raises(StateConsistencyError) as error:
        await manager.verify_rebuild("run_state")
    assert error.value.code == "state_consistency_failed"


async def test_scoped_context_assembler_redacts_filters_and_fails_closed() -> None:
    manager, snapshots, journal, content_store = _manager()
    session_commit = await manager.apply(
        _proposal(
            proposal_id="prop_session",
            changes={
                "history": ["turn-1"],
                "pii": "private-session",
                "nested": {"score": 0.7},
            },
        )
    )
    learner_commit = await manager.apply(
        _proposal(
            proposal_id="prop_learner",
            scope="learner",
            scope_id="l1",
            changes={"pii": "private-learner", "name": "Secret Name"},
        )
    )
    assert session_commit.journal_seq == 1
    assert learner_commit.journal_seq == 2
    assert await journal.latest_seq("run_state") == 2
    assert content_store is manager.content_store
    assert snapshots is manager.snapshots

    assembler = StateContextAssembler()
    task = _task()
    context = await assembler.assemble(
        run_id="run_ctx",
        task=task,
        reader=manager,
        scope_ids={"session": "s1", "learner": "l1"},
        required_scopes=("session",),
        redact_fields={"session": ("pii",)},
        purpose="step:ctx",
    )
    assert context.state_scopes == ("session",)
    assert context.get("session", "history") == ["turn-1"]
    assert context.get("session", "nested") == {"score": 0.7}
    assert context.get("session", "pii") is None
    assert context.get("learner", "pii") is None
    assert not context.has_scope("learner")
    assert context.scope_revisions[0].scope == "session"
    assert context.scope_revisions[0].revision == 1
    reasons = {(item.scope, item.key, item.reason) for item in context.exclusions}
    assert ("session", "pii", "field_redacted") in reasons
    assert context.assembly_hash is not None

    # Same logical view content/state yields the same assembly hash.
    again = await assembler.assemble(
        run_id="run_ctx",
        task=task,
        reader=manager,
        scope_ids={"session": "s1", "learner": "l1"},
        required_scopes=("session",),
        redact_fields={"session": ("pii",)},
        purpose="step:ctx",
    )
    assert again.assembly_hash == context.assembly_hash

    # Required unpermitted scope fails closed.
    with pytest.raises(ContextUnavailableError) as unpermitted:
        await assembler.assemble(
            run_id="run_ctx",
            task=task,
            reader=manager,
            scope_ids={"session": "s1", "learner": "l1"},
            required_scopes=("learner",),
        )
    assert unpermitted.value.code == "context_unavailable"

    # Missing scope id and missing snapshot fail closed for required scope.
    with pytest.raises(ContextUnavailableError):
        await assembler.assemble(
            run_id="run_ctx",
            task=task,
            reader=manager,
            scope_ids={},
            required_scopes=("session",),
        )
    with pytest.raises(ContextUnavailableError):
        await assembler.assemble(
            run_id="run_ctx",
            task=task,
            reader=manager,
            scope_ids={"session": "missing"},
            required_scopes=("session",),
        )

    # Tombstoned required context fails closed.
    await manager.erase("session", "s1", run_id="run_state")
    with pytest.raises(ContextUnavailableError):
        await assembler.assemble(
            run_id="run_ctx",
            task=task,
            reader=manager,
            scope_ids={"session": "s1"},
            required_scopes=("session",),
        )

    # Non-required tombstone is simply excluded.
    optional = await assembler.assemble(
        run_id="run_ctx",
        task=task,
        reader=manager,
        scope_ids={"session": "s1"},
    )
    assert optional.entries == ()
    assert any(
        item.scope == "session" and item.reason == "state_tombstoned"
        for item in optional.exclusions
    )


async def test_scoped_context_builder_rejects_unknown_state_scope() -> None:
    with pytest.raises(ValidationError):
        PermittedScope(state_scopes=("",))
    # Builder itself filters by task scopes; assembler rejects unknown state scopes.
    task = _task(permitted_scope=PermittedScope(state_scopes=("unknown_scope",)))
    built = ScopedContextBuilder().build(
        run_id="run_ctx",
        task=task,
        available={"unknown_scope": {"secret": "x"}},
    )
    assert built.get("unknown_scope", "secret") == "x"
    manager, _, _, _ = _manager()
    with pytest.raises(ContextUnavailableError):
        await StateContextAssembler().assemble(
            run_id="run_ctx",
            task=task,
            reader=manager,
            scope_ids={"unknown_scope": "u1"},
        )


async def test_lifecycle_transition_tables_and_fail_closed_invalid_moves() -> None:
    run = RunLifecycle(run_id="run_1")
    event = run.transition(RunState.VALIDATING, reason="loaded")
    assert event.from_state == "created" and event.to_state == "validating"
    run.transition(RunState.RUNNING, reason="validated")
    run.transition(RunState.COMPLETED, reason="done")
    assert len(run.events) == 3
    with pytest.raises(InvalidTransitionError):
        run.transition(RunState.RUNNING, reason="illegal")
    assert run.state is RunState.COMPLETED
    validate_run_transition(RunState.CREATED, RunState.CANCELLED)

    task = TaskLifecycle(
        run_id="run_1", task_id="task_1", step_id="step_1", attempt=1
    )
    for state in (
        TaskState.READY,
        TaskState.DISPATCHED,
        TaskState.RUNNING,
        TaskState.SUBMITTED,
        TaskState.VALIDATING,
        TaskState.SUCCEEDED,
    ):
        task.transition(state, reason="step")
    assert task.state is TaskState.SUCCEEDED
    with pytest.raises(InvalidTransitionError):
        task.transition(TaskState.RUNNING, reason="stale")
    assert task.state is TaskState.SUCCEEDED

    rejected = TaskLifecycle(
        run_id="run_1", task_id="task_2", step_id="step_2", attempt=1
    )
    rejected.transition(TaskState.READY, reason="ready")
    rejected.transition(TaskState.REJECTED, reason="invalid_contract")
    assert rejected.state is TaskState.REJECTED
    validate_task_transition(TaskState.PENDING, TaskState.CANCELLED)


async def test_journal_idempotency_conflict_chain_and_checkpoint_store() -> None:
    journal = InMemoryJournal()
    draft = JournalEventDraft(
        event_id="evt_fixed",
        run_id="run_j",
        event_type=JournalEventType.RUN_TRANSITION,
        payload_hash="hash_1",
        details={"to": "validating"},
    )
    first = await journal.append(draft)
    assert first.seq == 1
    assert first.prev_hash is None
    assert first.event_hash == compute_event_hash(
        draft, seq=1, prev_hash=None
    )

    same = await journal.append(draft)
    assert same == first
    conflicting = draft.model_copy(update={"payload_hash": "hash_2"})
    with pytest.raises(JournalDuplicateConflictError):
        await journal.append(conflicting)

    second = await journal.append(
        JournalEventDraft(
            run_id="run_j",
            event_type=JournalEventType.POLICY_DECISION,
            payload_hash="hash_3",
            details={"decision": "allow"},
        )
    )
    assert second.seq == 2
    assert second.prev_hash == first.event_hash
    assert await journal.verify_chain("run_j")
    assert await journal.latest_event("run_j") == second
    assert await journal.get("run_j", "evt_fixed") == first
    assert await journal.discard_last("run_j", "evt_fixed") is False
    assert await journal.discard_last("run_j", second.event_id) is True
    assert await journal.latest_seq("run_j") == 1
    assert await journal.verify_chain("run_j")

    checkpoints = InMemoryCheckpointStore()
    workflow = _workflow()
    base = {
        "run_id": "run_j",
        "trace_id": "trace_j",
        "workflow": workflow,
        "workflow_hash": "wf_hash",
        "journal_seq": 1,
        "run_state": RunState.RUNNING,
        "next_step_index": 0,
    }
    ckpt1 = RunCheckpoint(checkpoint_id="ckpt_1", **base)
    stored1 = await checkpoints.put(ckpt1)
    assert stored1.digest() == ckpt1.digest()
    assert await checkpoints.put(ckpt1.model_copy(deep=True)) == stored1
    with pytest.raises(CheckpointConsistencyError):
        await checkpoints.put(
            ckpt1.model_copy(update={"next_step_index": 1})
        )
    ckpt2 = RunCheckpoint(
        checkpoint_id="ckpt_2",
        **{**base, "journal_seq": 2, "next_step_index": 1},
    )
    await checkpoints.put(ckpt2)
    latest = await checkpoints.latest("run_j")
    assert latest is not None and latest.checkpoint_id == "ckpt_2"
    assert [item.checkpoint_id for item in await checkpoints.list("run_j")] == [
        "ckpt_1",
        "ckpt_2",
    ]


def test_deterministic_fault_injector_port_and_schedule() -> None:
    first = DeterministicFaultInjector.from_seed(
        seed=11,
        points=[FaultPoint.BEFORE_DISPATCH.value, FaultPoint.AFTER_AGENT_RESULT.value],
        failure_rate=0.5,
        horizon=16,
    )
    second = DeterministicFaultInjector.from_seed(
        seed=11,
        points=[FaultPoint.BEFORE_DISPATCH.value, FaultPoint.AFTER_AGENT_RESULT.value],
        failure_rate=0.5,
        horizon=16,
    )
    assert first.schedule == second.schedule
    assert first.schedule_entries() == second.schedule_entries()
    assert all(
        entry.action == FaultAction.FAIL.value
        for entry in first.schedule_entries()
    )
    # Explicit schedule next_action counts per point and is fail-closed when absent.
    scheduled = DeterministicFaultInjector(
        {
            (FaultPoint.BEFORE_DISPATCH.value, 1): FaultAction.FAIL.value,
            (FaultPoint.JOURNAL_APPEND.value, 0): FaultAction.CRASH.value,
        }
    )
    assert scheduled.next_action(FaultPoint.BEFORE_DISPATCH.value) is None
    assert scheduled.next_action(FaultPoint.BEFORE_DISPATCH.value) == ("fail", 1)
    assert scheduled.next_action(FaultPoint.BEFORE_DISPATCH.value) is None
    assert scheduled.next_action(FaultPoint.JOURNAL_APPEND.value) == ("crash", 0)
    scheduled.reset()
    assert scheduled.next_action(FaultPoint.BEFORE_DISPATCH.value) is None
    with pytest.raises(ValueError):
        DeterministicFaultInjector.from_seed(
            seed=1, points=[], failure_rate=1.1
        )
