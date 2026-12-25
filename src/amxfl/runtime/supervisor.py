"""Execution Supervisor for bounded attempts, recovery, state commits, and replay."""
from __future__ import annotations

import asyncio
import copy
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import Field

from amxfl.coordination.contracts import (
    AgentResult,
    FailureInfo,
    HandoffRecord,
    TaskContract,
    TaskStatus,
)
from amxfl.coordination.descriptors import CapabilityDescriptor
from amxfl.coordination.discovery import CapabilityRegistry
from amxfl.coordination.errors import (
    ContractValidationError,
    CoordinationError,
    InputBindingError,
)
from amxfl.coordination.protocols import StepSpec
from amxfl.coordination.validation import (
    ContractCatalog,
    EnvelopeDeduplicator,
    HandoffValidator,
)
from amxfl.core.contracts import StrictModel, new_id
from amxfl.observability.tracing import canonical_hash
from amxfl.runtime.checkpoints import (
    CheckpointStore,
    InMemoryCheckpointStore,
    ReconciliationItem,
    RunCheckpoint,
    StepCheckpoint,
)
from amxfl.runtime.errors import (
    ActionDeniedError,
    ActionError,
    ActionHeldError,
    CheckpointNotFoundError,
    ExecutionCancelledError,
    ExecutionTimeoutError,
    InjectedFaultError,
    ReplayMismatchError,
    RuntimeControlError,
    SimulatedCrash,
    StaleAttemptError,
)
from amxfl.runtime.execution import (
    ActionBroker,
    ActionRecord,
    AttemptGuard,
    AttemptToken,
    ExecutionBackend,
    LocalAsyncExecutionBackend,
    compute_action_idempotency_key,
)
from amxfl.runtime.faults import (
    FaultAction,
    FaultInjector,
    FaultPoint,
    NoFaultInjector,
)
from amxfl.runtime.journal import (
    InMemoryJournal,
    JournalEvent,
    JournalEventDraft,
    JournalEventType,
    JournalPort,
)
from amxfl.runtime.lifecycle import (
    LifecycleEvent,
    RunLifecycle,
    RunState,
    TaskLifecycle,
    TaskState,
    validate_run_transition,
    validate_task_transition,
)
from amxfl.runtime.replay import (
    RecordedActionOutput,
    RecordedAgentOutcome,
    RunManifest,
)
from amxfl.runtime.workflow import WorkflowSpec
from amxfl.state.manager import StateCommitHooks
from amxfl.state.memory import (
    ContentStore,
    InMemoryContentStore,
    InMemorySnapshotStore,
    SnapshotStore,
)
from amxfl.state.models import STATE_SCOPES, StateEnvelope, StateProposal
from amxfl.state.views import (
    ContextUnavailableError,
    StateContextAssembler,
)

RunOutcomeStatus = Literal["completed", "failed", "held", "cancelled"]
SUPPORTED_POLICY_VERSIONS: dict[str, frozenset[str]] = {
    "structural": frozenset({"1.0.0"})
}
_RUN_OUTCOME_BY_STATE: dict[RunState, RunOutcomeStatus] = {
    RunState.CREATED: "failed",
    RunState.VALIDATING: "failed",
    RunState.RUNNING: "failed",
    RunState.WAITING: "failed",
    RunState.COMPLETED: "completed",
    RunState.FAILED: "failed",
    RunState.HELD: "held",
    RunState.CANCELLED: "cancelled",
}


class SupervisedRunResult(StrictModel):
    """Result and audit bundle for one supervised workflow run."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    workflow_version: str = Field(min_length=1)
    status: RunOutcomeStatus
    output: dict[str, Any] | None = None
    failure: FailureInfo | None = None
    lifecycle_events: tuple[LifecycleEvent, ...] = ()
    handoffs: tuple[HandoffRecord, ...] = ()
    task_results: tuple[AgentResult, ...] = ()
    action_records: tuple[ActionRecord, ...] = ()
    reconciliation_items: tuple[ReconciliationItem, ...] = ()
    journal_events: tuple[JournalEvent, ...] = ()
    journal_seq: int = Field(default=0, ge=0)
    final_state: tuple[StateEnvelope, ...] = ()
    manifest: RunManifest


async def _emit_fault_and_raise(
    *,
    injector: FaultInjector,
    journal: JournalPort,
    point: str,
    action: str,
    event_index: int,
    run_id: str,
    task_id: str | None = None,
    step_id: str | None = None,
    attempt: int | None = None,
) -> str:
    details = {"point": point, "action": action, "event_index": event_index}
    await journal.append(
        JournalEventDraft(
            run_id=run_id,
            event_type=JournalEventType.FAULT_INJECTED,
            actor="fault_injector",
            task_id=task_id,
            step_id=step_id,
            attempt=attempt,
            payload_hash=canonical_hash(details),
            details=details,
        )
    )
    if action == FaultAction.CRASH.value:
        raise SimulatedCrash(point, event_index)
    if action in (FaultAction.FAIL.value,):
        raise InjectedFaultError(point, action, event_index)
    if action == FaultAction.TIMEOUT.value:
        raise ExecutionTimeoutError(
            f"Injected timeout at {point}",
            details=details,
        )
    if action == FaultAction.CANCEL.value:
        raise ExecutionCancelledError(
            f"Injected cancellation at {point}",
            details=details,
        )
    return action


class _StateCommitFaultHooks(StateCommitHooks):
    """Apply deterministic faults at state manager commit boundaries."""

    def __init__(self, *, injector: FaultInjector, journal: JournalPort) -> None:
        self.injector = injector
        self.journal = journal

    @staticmethod
    def _raise_for_action(point: str, action: str, index: int) -> None:
        if action == FaultAction.CRASH.value:
            raise SimulatedCrash(point, index)
        if action == FaultAction.FAIL.value:
            raise InjectedFaultError(point, action, index)
        if action == FaultAction.TIMEOUT.value:
            raise ExecutionTimeoutError(
                f"Injected timeout at {point}",
                details={"point": point, "action": action, "event_index": index},
            )
        if action == FaultAction.CANCEL.value:
            raise ExecutionCancelledError(
                f"Injected cancellation at {point}",
                details={"point": point, "action": action, "event_index": index},
            )

    async def _check(
        self, point: str, proposal: StateProposal, *, journal_fault: bool = True
    ) -> None:
        result = self.injector.next_action(point)
        if result is None:
            return
        action, index = result
        if journal_fault:
            await _emit_fault_and_raise(
                injector=self.injector,
                journal=self.journal,
                point=point,
                action=action,
                event_index=index,
                run_id=proposal.run_id,
                task_id=proposal.task_id,
                attempt=None,
            )
        else:
            # Do not append after STATE_COMMITTED here: the State Manager rolls back
            # the just-appended state event when this hook raises.
            self._raise_for_action(point, action, index)

    async def before_commit(self, proposal: StateProposal) -> None:
        await self._check(FaultPoint.BEFORE_STATE_COMMIT.value, proposal)

    async def after_journal_append(
        self, proposal: StateProposal, event_id: str
    ) -> None:
        await self._check(
            FaultPoint.AFTER_JOURNAL_APPEND.value, proposal, journal_fault=False
        )

    async def after_commit(
        self, proposal: StateProposal, snapshot: StateEnvelope
    ) -> None:
        await self._check(FaultPoint.AFTER_STATE_COMMIT.value, proposal)


@dataclass
class _RunContext:
    run_id: str
    trace_id: str
    workflow: WorkflowSpec
    initial_snapshots: tuple[StateEnvelope, ...]
    run_lifecycle: RunLifecycle
    lifecycle_events: list[LifecycleEvent] = field(default_factory=list)
    handoffs: list[HandoffRecord] = field(default_factory=list)
    task_results: list[AgentResult] = field(default_factory=list)
    action_records: list[ActionRecord] = field(default_factory=list)
    completed_steps: list[StepCheckpoint] = field(default_factory=list)
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    next_step_index: int = 0
    tokens_used: int = 0
    tool_calls_used: int = 0
    recorded_outcomes: list[RecordedAgentOutcome] = field(default_factory=list)
    recorded_action_outputs: list[RecordedActionOutput] = field(default_factory=list)
    reconciliation_items: list[ReconciliationItem] = field(default_factory=list)
    guard: AttemptGuard = field(default_factory=AttemptGuard)
    deduplicator: EnvelopeDeduplicator = field(default_factory=EnvelopeDeduplicator)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    started_monotonic_ms: int = 0
    output: dict[str, Any] | None = None
    failure: FailureInfo | None = None

    @property
    def completed_step_ids(self) -> set[str]:
        return {item.step_id for item in self.completed_steps}


@dataclass
class _StepOutcome:
    ok: bool
    output: dict[str, Any] | None = None
    result: AgentResult | None = None
    failure: FailureInfo | None = None
    terminal_status: RunOutcomeStatus | None = None
    attempts: int = 1
    state_commit_ids: tuple[str, ...] = ()
    action_records: tuple[ActionRecord, ...] = ()
    reconciliation: ReconciliationItem | None = None


class RuntimeSupervisor:
    """Supervises declared workflow steps under budgets, faults, and replay."""

    def __init__(
        self,
        *,
        registry: CapabilityRegistry,
        contracts: ContractCatalog,
        state_manager: Any,
        journal: JournalPort,
        checkpoints: CheckpointStore,
        content_store: ContentStore,
        execution_backend: ExecutionBackend | None = None,
        action_broker: ActionBroker | None = None,
        fault_injector: FaultInjector | None = None,
        context_assembler: StateContextAssembler | None = None,
        monotonic_ms: Callable[[], int] | None = None,
        recorded_outcomes: Mapping[tuple[str, int], RecordedAgentOutcome] | None = None,
        recorded_action_outputs: Mapping[str, RecordedActionOutput] | None = None,
        replay_mode: bool = False,
    ) -> None:
        self.registry = registry
        self.contracts = contracts
        self.state_manager = state_manager
        self.journal = journal
        self.checkpoints = checkpoints
        self.content_store = content_store
        self.execution_backend = execution_backend or LocalAsyncExecutionBackend()
        self.action_broker = action_broker or ActionBroker(allowed_actions=())
        self.fault_injector: FaultInjector = fault_injector or NoFaultInjector()
        self.validator = HandoffValidator(contracts)
        self.context_assembler = context_assembler or StateContextAssembler()
        self.monotonic_ms = monotonic_ms or (lambda: int(time.monotonic() * 1000))
        self.recorded_outcomes = dict(recorded_outcomes or {})
        self.recorded_action_outputs = dict(recorded_action_outputs or {})
        self.replay_mode = replay_mode
        self._restored_snapshots: tuple[StateEnvelope, ...] = ()
        self._cancel_events: dict[str, asyncio.Event] = {}

    @classmethod
    def create(
        cls,
        *,
        registry: CapabilityRegistry,
        contracts: ContractCatalog,
        fault_injector: FaultInjector | None = None,
        action_broker: ActionBroker | None = None,
        execution_backend: ExecutionBackend | None = None,
        snapshots: SnapshotStore | None = None,
        journal: JournalPort | None = None,
        content_store: ContentStore | None = None,
        checkpoints: CheckpointStore | None = None,
        monotonic_ms: Callable[[], int] | None = None,
        recorded_outcomes: Mapping[tuple[str, int], RecordedAgentOutcome] | None = None,
        recorded_action_outputs: Mapping[str, RecordedActionOutput] | None = None,
        replay_mode: bool = False,
    ) -> RuntimeSupervisor:
        from amxfl.state.manager import StateManager

        fault_injector = fault_injector or NoFaultInjector()
        journal = journal or InMemoryJournal()
        snapshots = snapshots or InMemorySnapshotStore()
        content_store = content_store or InMemoryContentStore()
        checkpoints = checkpoints or InMemoryCheckpointStore()
        hooks = _StateCommitFaultHooks(injector=fault_injector, journal=journal)
        state_manager = StateManager(
            snapshots=snapshots,
            journal=journal,
            content_store=content_store,
            hooks=hooks,
        )
        return cls(
            registry=registry,
            contracts=contracts,
            state_manager=state_manager,
            journal=journal,
            checkpoints=checkpoints,
            content_store=content_store,
            execution_backend=execution_backend,
            action_broker=action_broker,
            fault_injector=fault_injector,
            monotonic_ms=monotonic_ms,
            recorded_outcomes=recorded_outcomes,
            recorded_action_outputs=recorded_action_outputs,
            replay_mode=replay_mode,
        )

    def restore_initial_snapshots(self, snapshots: Sequence[StateEnvelope]) -> None:
        """Note initial snapshots; ``run`` restores them before execution."""
        self._restored_snapshots = tuple(snapshots)

    def request_cancellation(self, run_id: str) -> None:
        """Request cooperative cancellation of an in-flight run."""
        event = self._cancel_events.setdefault(run_id, asyncio.Event())
        event.set()

    cancel = request_cancellation

    async def _restore_store(self, snapshots: Sequence[StateEnvelope]) -> None:
        for envelope in snapshots:
            await self.state_manager.snapshots.restore(envelope)
            if not envelope.tombstone:
                await self.content_store.put(envelope.value)

    async def _fault_action(
        self,
        ctx: _RunContext,
        point: str,
        *,
        task_id: str | None = None,
        step_id: str | None = None,
        attempt: int | None = None,
    ) -> str | None:
        result = self.fault_injector.next_action(point)
        if result is None:
            return None
        action, index = result
        if action == FaultAction.FAIL.value and point == FaultPoint.CHECKPOINT_WRITE.value:
            raise InjectedFaultError(point, action, index)
        if action == FaultAction.TIMEOUT.value and point == FaultPoint.CHECKPOINT_WRITE.value:
            raise InjectedFaultError(point, action, index)
        if action == FaultAction.CANCEL.value and point == FaultPoint.CHECKPOINT_WRITE.value:
            raise InjectedFaultError(point, action, index)
        return await _emit_fault_and_raise(
            injector=self.fault_injector,
            journal=self.journal,
            point=point,
            action=action,
            event_index=index,
            run_id=ctx.run_id,
            task_id=task_id,
            step_id=step_id,
            attempt=attempt,
        )

    async def _append_journal(
        self,
        ctx: _RunContext,
        *,
        event_type: JournalEventType,
        payload_hash: str,
        details: dict[str, Any],
        actor: str = "supervisor",
        task_id: str | None = None,
        step_id: str | None = None,
        attempt: int | None = None,
        scope: str | None = None,
        scope_id: str | None = None,
        revision: int | None = None,
        causation_id: str | None = None,
    ) -> JournalEvent:
        await self._fault_action(
            ctx,
            FaultPoint.JOURNAL_APPEND.value,
            task_id=task_id,
            step_id=step_id,
            attempt=attempt,
        )
        return await self.journal.append(
            JournalEventDraft(
                run_id=ctx.run_id,
                event_type=event_type,
                actor=actor,
                causation_id=causation_id,
                task_id=task_id,
                step_id=step_id,
                attempt=attempt,
                scope=scope,
                scope_id=scope_id,
                revision=revision,
                payload_hash=payload_hash,
                details=details,
            )
        )

    async def _transition_run(
        self,
        ctx: _RunContext,
        to_state: RunState,
        reason: str,
        *,
        actor: str = "supervisor",
    ) -> LifecycleEvent:
        validate_run_transition(ctx.run_lifecycle.state, to_state)
        details = {
            "entity_type": "run",
            "entity_id": ctx.run_id,
            "from_state": ctx.run_lifecycle.state.value,
            "to_state": to_state.value,
            "reason": reason,
        }
        await self._append_journal(
            ctx,
            event_type=JournalEventType.RUN_TRANSITION,
            actor=actor,
            payload_hash=canonical_hash(details),
            details=details,
        )
        event = ctx.run_lifecycle.transition(to_state, reason=reason, actor=actor)
        ctx.lifecycle_events.append(event)
        return event

    async def _transition_task(
        self,
        ctx: _RunContext,
        lifecycle: TaskLifecycle,
        to_state: TaskState,
        reason: str,
        *,
        actor: str = "supervisor",
    ) -> LifecycleEvent:
        validate_task_transition(lifecycle.state, to_state)
        details = {
            "entity_type": "task",
            "entity_id": lifecycle.task_id,
            "task_id": lifecycle.task_id,
            "step_id": lifecycle.step_id,
            "attempt": lifecycle.attempt,
            "from_state": lifecycle.state.value,
            "to_state": to_state.value,
            "reason": reason,
        }
        await self._append_journal(
            ctx,
            event_type=JournalEventType.TASK_TRANSITION,
            actor=actor,
            task_id=lifecycle.task_id,
            step_id=lifecycle.step_id,
            attempt=lifecycle.attempt,
            payload_hash=canonical_hash(details),
            details=details,
        )
        event = lifecycle.transition(to_state, reason=reason, actor=actor)
        ctx.lifecycle_events.append(event)
        return event

    async def _journal_handoff(
        self, ctx: _RunContext, handoff: HandoffRecord
    ) -> None:
        details = {
            "run_id": handoff.run_id,
            "task_id": handoff.task_id,
            "step_id": handoff.step_id,
            "capability": handoff.capability,
            "capability_version": handoff.capability_version,
            "agent_id": handoff.agent_id,
            "attempt": handoff.attempt,
            "contract_validated": handoff.contract_validated,
            "result_validated": handoff.result_validated,
            "reason": handoff.reason,
            "input_hash": handoff.input_hash,
            "output_hash": handoff.output_hash,
            "result_status": handoff.result_status,
        }
        await self._append_journal(
            ctx,
            event_type=JournalEventType.HANDOFF_RECORDED,
            actor="supervisor",
            payload_hash=canonical_hash(details),
            details=details,
            task_id=handoff.task_id,
            step_id=handoff.step_id,
            attempt=handoff.attempt,
        )
        ctx.handoffs.append(handoff)

    def _make_handoff(
        self,
        *,
        task: TaskContract,
        step: StepSpec,
        agent_id: str | None,
        attempt: int,
        contract_validated: bool,
        result_validated: bool,
        reason: str | None,
        input_hash: str | None,
        output_hash: str | None = None,
        result_status: TaskStatus | None = None,
    ) -> HandoffRecord:
        return HandoffRecord(
            handoff_id=f"handoff_{task.workflow_run_id}_{task.step_id}_{attempt}",
            run_id=task.workflow_run_id,
            task_id=task.task_id,
            step_id=step.step_id,
            capability=step.capability,
            capability_version=step.capability_version,
            agent_id=agent_id,
            attempt=attempt,
            contract_validated=contract_validated,
            result_validated=result_validated,
            reason=reason,
            input_hash=input_hash,
            output_hash=output_hash,
            result_status=result_status,
        )

    # -------------------------------------------------------------- run lifecycle

    async def run(
        self,
        workflow: WorkflowSpec,
        *,
        run_id: str | None = None,
        trace_id: str | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> SupervisedRunResult:
        if self._restored_snapshots:
            await self._restore_store(self._restored_snapshots)
            self._restored_snapshots = ()
        run_id = run_id or new_id("run")
        trace_id = trace_id or new_id("trace")
        if cancel_event is None:
            cancel_event = self._cancel_events.setdefault(run_id, asyncio.Event())
        else:
            self._cancel_events[run_id] = cancel_event
        initial_snapshots = await self.state_manager.list_snapshots()
        ctx = _RunContext(
            run_id=run_id,
            trace_id=trace_id,
            workflow=workflow,
            initial_snapshots=initial_snapshots,
            run_lifecycle=RunLifecycle(run_id=run_id),
            started_monotonic_ms=self.monotonic_ms(),
            cancel_event=cancel_event,
        )
        try:
            await self._transition_run(ctx, RunState.VALIDATING, "workflow_loaded")
            validation_error = await self._validate_workflow(ctx)
            if validation_error is not None:
                await self._transition_run(
                    ctx, RunState.FAILED, validation_error.code
                )
                return await self._finalize(
                    ctx, "failed", failure=validation_error
                )
            await self._transition_run(ctx, RunState.RUNNING, "validation_passed")
            await self._checkpoint(ctx)
            return await self._execute_steps(ctx)
        except SimulatedCrash:
            raise
        except ExecutionCancelledError as exc:
            return await self._cancel_from_exception(ctx, exc)
        except (InjectedFaultError, ExecutionTimeoutError) as exc:
            return await self._fail_from_exception(ctx, exc)

    async def resume(self, run_id: str) -> SupervisedRunResult:
        checkpoint = await self.checkpoints.latest(run_id)
        if checkpoint is None:
            raise CheckpointNotFoundError(
                "No checkpoint exists for run", details={"run_id": run_id}
            )
        lifecycle = RunLifecycle(
            run_id=checkpoint.run_id, state=checkpoint.run_state
        )
        ctx = _RunContext(
            run_id=checkpoint.run_id,
            trace_id=checkpoint.trace_id,
            workflow=checkpoint.workflow,
            initial_snapshots=checkpoint.initial_state_snapshots,
            run_lifecycle=lifecycle,
            lifecycle_events=list(checkpoint.lifecycle_events),
            handoffs=list(checkpoint.handoffs),
            task_results=list(checkpoint.task_results),
            action_records=list(checkpoint.action_records),
            completed_steps=list(checkpoint.completed_steps),
            outputs={
                item.step_id: copy.deepcopy(item.output)
                for item in checkpoint.completed_steps
            },
            next_step_index=checkpoint.next_step_index,
            tokens_used=checkpoint.tokens_used,
            tool_calls_used=checkpoint.tool_calls_used,
            recorded_outcomes=list(checkpoint.recorded_outcomes),
            recorded_action_outputs=list(checkpoint.recorded_action_outputs),
            reconciliation_items=list(checkpoint.reconciliation_items),
            cancel_event=self._cancel_events.setdefault(
                checkpoint.run_id, asyncio.Event()
            ),
            started_monotonic_ms=self.monotonic_ms(),
            output=checkpoint.output,
            failure=checkpoint.failure,
        )
        if ctx.run_lifecycle.state in {
            RunState.COMPLETED,
            RunState.FAILED,
            RunState.HELD,
            RunState.CANCELLED,
        }:
            status = _RUN_OUTCOME_BY_STATE[ctx.run_lifecycle.state]
            return await self._finalize(ctx, status, output=ctx.output, failure=ctx.failure)
        await self._append_journal(
            ctx,
            event_type=JournalEventType.RECOVERY_ACTION,
            payload_hash=canonical_hash(
                {"action": "resume_from_checkpoint", "checkpoint_id": checkpoint.checkpoint_id}
            ),
            details={
                "action": "resume_from_checkpoint",
                "checkpoint_id": checkpoint.checkpoint_id,
                "journal_seq": checkpoint.journal_seq,
            },
        )
        return await self._execute_steps(ctx)

    async def _validate_workflow(self, ctx: _RunContext) -> FailureInfo | None:
        workflow = ctx.workflow
        unknown_workflow_scopes = sorted(
            set(workflow.permitted_scope.state_scopes) - set(STATE_SCOPES)
        )
        if unknown_workflow_scopes:
            return FailureInfo(
                code="state_scope_violation",
                message="Workflow permitted scope names unknown state scopes",
                details={"scopes": unknown_workflow_scopes},
            )
        structural_version = workflow.policy_versions.get("structural")
        if (
            structural_version is None
            or structural_version
            not in SUPPORTED_POLICY_VERSIONS.get("structural", frozenset())
        ):
            return FailureInfo(
                code="policy_unavailable",
                message="Required structural policy version is missing or unsupported",
                details={
                    "required_policy": "structural",
                    "policy_version": structural_version,
                },
            )
        try:
            await self._fault_action(
                ctx, FaultPoint.POLICY_EVALUATION.value, task_id=None
            )
        except SimulatedCrash:
            raise
        except ExecutionCancelledError:
            raise
        except (InjectedFaultError, ExecutionTimeoutError) as exc:
            return FailureInfo(
                code=getattr(exc, "code", "policy_evaluation_failed"),
                message=str(exc),
            )
        try:
            for step in workflow.steps:
                unknown_step_scopes = sorted(
                    set(step.permitted_scope.state_scopes) - set(STATE_SCOPES)
                )
                if unknown_step_scopes:
                    raise ContractValidationError(
                        f"step {step.step_id} permitted scope names unknown state scopes",
                        details={"scopes": unknown_step_scopes},
                    )
                self.validator.validate_scope_narrowing(
                    step.permitted_scope,
                    workflow.permitted_scope,
                    label=f"step {step.step_id}",
                )
                self.validator.validate_budget_within(step.budget, workflow.budget)
        except ContractValidationError as exc:
            return FailureInfo(code=exc.code, message=str(exc), retryable=False)
        for scope in workflow.required_state_scopes:
            scope_id = workflow.state_scope_ids.get(scope)
            if scope_id is None:
                return FailureInfo(
                    code="context_unavailable",
                    message=f"Required context scope {scope!r} has no scope id",
                )
            snapshot = await self.state_manager.get(scope, scope_id)
            if snapshot is None or snapshot.tombstone:
                return FailureInfo(
                    code="context_unavailable",
                    message=f"Required context snapshot {scope}:{scope_id} is unavailable",
                )
        if self.monotonic_ms() - ctx.started_monotonic_ms > workflow.budget.deadline_ms:
            return FailureInfo(
                code="deadline_exceeded",
                message="Workflow deadline exhausted before dispatch",
            )
        await self._append_journal(
            ctx,
            event_type=JournalEventType.POLICY_DECISION,
            actor="structural_policy",
            payload_hash=canonical_hash(
                {
                    "decision": "allow",
                    "workflow_id": workflow.workflow_id,
                    "policy_versions": workflow.policy_versions,
                }
            ),
            details={
                "decision": "allow",
                "policy_id": "structural_validation",
                "policy_version": workflow.policy_versions.get("structural", "1.0.0"),
                "workflow_id": workflow.workflow_id,
                "workflow_version": workflow.workflow_version,
            },
        )
        return None

    async def _execute_steps(self, ctx: _RunContext) -> SupervisedRunResult:
        workflow = ctx.workflow
        while ctx.next_step_index < len(workflow.steps):
            if ctx.run_lifecycle.state == RunState.CANCELLED:
                return await self._finalize(
                    ctx, "cancelled", failure=ctx.failure
                )
            if ctx.run_lifecycle.state != RunState.RUNNING:
                status = _RUN_OUTCOME_BY_STATE[ctx.run_lifecycle.state]
                return await self._finalize(
                    ctx, status, output=ctx.output, failure=ctx.failure
                )
            step = workflow.steps[ctx.next_step_index]
            if step.step_id in ctx.completed_step_ids:
                ctx.next_step_index += 1
                continue
            elapsed = self.monotonic_ms() - ctx.started_monotonic_ms
            if elapsed > workflow.budget.deadline_ms:
                failure = FailureInfo(
                    code="deadline_exceeded",
                    message="Workflow deadline exceeded before next dispatch",
                )
                await self._transition_run(ctx, RunState.HELD, "deadline_exceeded")
                return await self._finalize(ctx, "held", failure=failure)
            try:
                input_data = self._resolve_input(step, ctx.outputs)
            except InputBindingError as exc:
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._transition_run(ctx, RunState.FAILED, exc.code)
                return await self._finalize(ctx, "failed", failure=failure)
            try:
                outcome = await self._run_step(ctx, step, input_data)
            except SimulatedCrash:
                raise
            except ReplayMismatchError as exc:
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._transition_run(ctx, RunState.FAILED, exc.code)
                return await self._finalize(ctx, "failed", failure=failure)
            if not outcome.ok:
                terminal = outcome.terminal_status or "failed"
                to_state = {
                    "failed": RunState.FAILED,
                    "held": RunState.HELD,
                    "cancelled": RunState.CANCELLED,
                    "completed": RunState.COMPLETED,
                }[terminal]
                reason = outcome.failure.code if outcome.failure else terminal
                await self._transition_run(ctx, to_state, reason)
                if outcome.reconciliation is not None:
                    ctx.reconciliation_items.append(outcome.reconciliation)
                return await self._finalize(
                    ctx, terminal, failure=outcome.failure
                )
            assert outcome.output is not None and outcome.result is not None
            ctx.outputs[step.step_id] = copy.deepcopy(outcome.output)
            ctx.completed_steps.append(
                StepCheckpoint(
                    step_id=step.step_id,
                    task_id=f"task_{ctx.run_id}_{step.step_id}",
                    attempts=outcome.attempts,
                    result=outcome.result,
                    output=copy.deepcopy(outcome.output),
                    state_commit_ids=outcome.state_commit_ids,
                    action_records=outcome.action_records,
                )
            )
            ctx.next_step_index += 1
            try:
                await self._checkpoint(ctx)
            except (InjectedFaultError, RuntimeControlError) as exc:
                failure = FailureInfo(
                    code="checkpoint_write_failed",
                    message=f"Checkpoint write failed: {type(exc).__name__}",
                )
                await self._transition_run(
                    ctx, RunState.FAILED, "checkpoint_write_failed"
                )
                return await self._finalize(ctx, "failed", failure=failure)
        ctx.output = copy.deepcopy(
            ctx.outputs.get(workflow.steps[-1].step_id, {})
        )
        await self._transition_run(ctx, RunState.COMPLETED, "workflow_completed")
        try:
            await self._checkpoint(ctx)
        except (InjectedFaultError, RuntimeControlError):
            pass
        return await self._finalize(ctx, "completed", output=ctx.output)

    async def _checkpoint(self, ctx: _RunContext) -> RunCheckpoint:
        await self._fault_action(ctx, FaultPoint.CHECKPOINT_WRITE.value)
        seq = await self.journal.latest_seq(ctx.run_id)
        checkpoint = RunCheckpoint(
            checkpoint_id=(
                f"ckpt_{ctx.run_id}_{seq}_{ctx.next_step_index}_"
                f"{len(ctx.completed_steps)}"
            ),
            run_id=ctx.run_id,
            trace_id=ctx.trace_id,
            workflow=ctx.workflow,
            workflow_hash=canonical_hash(ctx.workflow.model_dump(mode="json")),
            initial_state_snapshots=ctx.initial_snapshots,
            recorded_outcomes=tuple(ctx.recorded_outcomes),
            recorded_action_outputs=tuple(ctx.recorded_action_outputs),
            journal_seq=seq,
            run_state=ctx.run_lifecycle.state,
            next_step_index=ctx.next_step_index,
            completed_steps=tuple(ctx.completed_steps),
            lifecycle_events=tuple(ctx.lifecycle_events),
            handoffs=tuple(ctx.handoffs),
            task_results=tuple(ctx.task_results),
            action_records=tuple(ctx.action_records),
            tokens_used=ctx.tokens_used,
            tool_calls_used=ctx.tool_calls_used,
            output=ctx.output,
            failure=ctx.failure,
            reconciliation_items=tuple(ctx.reconciliation_items),
        )
        stored = await self.checkpoints.put(checkpoint)
        await self._append_journal(
            ctx,
            event_type=JournalEventType.CHECKPOINT_WRITTEN,
            payload_hash=stored.digest(),
            details={
                "checkpoint_id": stored.checkpoint_id,
                "journal_seq": stored.journal_seq,
                "next_step_index": stored.next_step_index,
            },
        )
        return stored

    async def _cancel_from_exception(
        self, ctx: _RunContext, exc: ExecutionCancelledError
    ) -> SupervisedRunResult:
        failure = FailureInfo(code=exc.code, message=str(exc))
        try:
            if ctx.run_lifecycle.state in {
                RunState.CREATED,
                RunState.VALIDATING,
                RunState.RUNNING,
                RunState.WAITING,
            }:
                await self._transition_run(ctx, RunState.CANCELLED, failure.code)
        except RuntimeControlError:
            pass
        return await self._finalize(ctx, "cancelled", failure=failure)

    async def _fail_from_exception(
        self, ctx: _RunContext, exc: Exception
    ) -> SupervisedRunResult:
        failure = FailureInfo(
            code=getattr(exc, "code", "runtime_error"),
            message=str(exc) or type(exc).__name__,
        )
        try:
            if ctx.run_lifecycle.state in {
                RunState.CREATED,
                RunState.VALIDATING,
                RunState.RUNNING,
                RunState.WAITING,
            }:
                await self._transition_run(
                    ctx, RunState.FAILED, failure.code
                )
        except RuntimeControlError:
            pass
        return await self._finalize(ctx, "failed", failure=failure)

    async def _finalize(
        self,
        ctx: _RunContext,
        status: RunOutcomeStatus,
        *,
        output: dict[str, Any] | None = None,
        failure: FailureInfo | None = None,
    ) -> SupervisedRunResult:
        if output is not None:
            ctx.output = output
        if failure is not None:
            ctx.failure = failure
        journal_events = await self.journal.events(ctx.run_id)
        journal_seq = await self.journal.latest_seq(ctx.run_id)
        final_state = await self.state_manager.list_snapshots()
        manifest = RunManifest.build(
            run_id=ctx.run_id,
            trace_id=ctx.trace_id,
            workflow=ctx.workflow,
            fault_schedule=self.fault_injector.schedule_entries(),
            initial_state_snapshots=ctx.initial_snapshots,
            recorded_outcomes=tuple(ctx.recorded_outcomes),
            recorded_action_outputs=tuple(ctx.recorded_action_outputs),
            clock_start_ms=ctx.started_monotonic_ms,
        )
        return SupervisedRunResult(
            run_id=ctx.run_id,
            trace_id=ctx.trace_id,
            workflow_id=ctx.workflow.workflow_id,
            workflow_version=ctx.workflow.workflow_version,
            status=status,
            output=ctx.output,
            failure=ctx.failure,
            lifecycle_events=tuple(ctx.lifecycle_events),
            handoffs=tuple(ctx.handoffs),
            task_results=tuple(ctx.task_results),
            action_records=tuple(ctx.action_records),
            reconciliation_items=tuple(ctx.reconciliation_items),
            journal_events=journal_events,
            journal_seq=journal_seq,
            final_state=final_state,
            manifest=manifest,
        )

    # -------------------------------------------------------------- step execution

    @staticmethod
    def _resolve_input(
        step: StepSpec, outputs: Mapping[str, dict[str, Any]]
    ) -> dict[str, Any]:
        resolved = copy.deepcopy(step.structured_input)
        for key, ref in step.input_refs.items():
            if ref.step_id not in outputs:
                raise InputBindingError(
                    f"Input binding for {key!r} references unavailable step {ref.step_id!r}"
                )
            source = outputs[ref.step_id]
            if ref.field is None:
                value = source
            else:
                if ref.field not in source:
                    raise InputBindingError(
                        f"Input binding for {key!r} references missing field "
                        f"{ref.field!r} on step {ref.step_id!r}"
                    )
                value = source[ref.field]
            resolved[key] = copy.deepcopy(value)
        return resolved

    @staticmethod
    def _scope_id_for(workflow: WorkflowSpec, scope: str, run_id: str, task_id: str) -> str:
        if scope in workflow.state_scope_ids:
            return workflow.state_scope_ids[scope]
        if scope == "framework_run":
            return run_id
        if scope == "task":
            return task_id
        if scope == "policy_audit":
            return run_id
        return "default"

    def _attempt_outcome_from_recorded(
        self, ctx: _RunContext, task_id: str, attempt: int
    ) -> RecordedAgentOutcome | None:
        return self.recorded_outcomes.get((task_id, attempt))

    async def _run_step(
        self,
        ctx: _RunContext,
        step: StepSpec,
        input_data: dict[str, Any],
    ) -> _StepOutcome:
        workflow = ctx.workflow
        task_id = f"task_{ctx.run_id}_{step.step_id}"
        max_attempts = step.budget.max_attempts
        attempt = 1
        state_commit_ids: list[str] = []
        step_action_records: list[ActionRecord] = []

        while attempt <= max_attempts:
            if ctx.cancel_event.is_set():
                failure = FailureInfo(
                    code="run_cancelled", message="Run was cancelled before dispatch"
                )
                return _StepOutcome(ok=False, failure=failure, terminal_status="cancelled")
            lifecycle = TaskLifecycle(
                run_id=ctx.run_id,
                task_id=task_id,
                step_id=step.step_id,
                attempt=attempt,
                state=TaskState.PENDING,
            )
            await self._transition_task(
                ctx, lifecycle, TaskState.READY, "attempt_ready"
            )
            task = TaskContract(
                task_id=task_id,
                workflow_run_id=ctx.run_id,
                step_id=step.step_id,
                capability=step.capability,
                capability_version=step.capability_version,
                input_contract=step.input_contract,
                output_contract=step.output_contract,
                structured_input=input_data,
                budget=step.budget,
                permitted_scope=step.permitted_scope,
                trace_id=ctx.trace_id,
                attempt=attempt,
            )
            input_hash = canonical_hash(input_data)

            # Cancellation fault boundary.
            try:
                await self._fault_action(
                    ctx,
                    FaultPoint.CANCELLATION.value,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
            except SimulatedCrash:
                raise
            except ExecutionCancelledError as exc:
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            except (InjectedFaultError, ExecutionTimeoutError) as exc:
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    None,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue

            # Pre-dispatch validation (scope/budget/discovery/contract/context).
            try:
                self.validator.validate_scope_narrowing(
                    step.permitted_scope, workflow.permitted_scope
                )
                self.validator.validate_budget_within(step.budget, workflow.budget)
            except ContractValidationError as exc:
                return await self._reject_predispatch(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    None,
                    input_hash,
                    reason=str(exc),
                    code=exc.code,
                )
            try:
                registered = self.registry.resolve(
                    capability_id=step.capability,
                    capability_version=step.capability_version,
                    input_contract=step.input_contract,
                    output_contract=step.output_contract,
                    explicit_agent_id=step.explicit_agent_id,
                )
            except CoordinationError as exc:
                return await self._reject_predispatch(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    None,
                    input_hash,
                    reason=str(exc),
                    code=exc.code,
                )
            agent = registered.agent
            descriptor = registered.descriptor
            agent_id = agent.agent_id
            try:
                normalized_input = self.validator.validate_task(task, descriptor)
            except ContractValidationError as exc:
                return await self._reject_predispatch(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    reason=str(exc),
                    code=exc.code,
                )
            task = task.model_copy(update={"structured_input": normalized_input})
            input_hash = canonical_hash(normalized_input)
            try:
                context = await self.context_assembler.assemble(
                    run_id=ctx.run_id,
                    task=task,
                    reader=self.state_manager,
                    scope_ids=workflow.state_scope_ids,
                    required_scopes=workflow.required_state_scopes,
                    redact_fields=workflow.redact_fields,
                    purpose=f"step:{step.step_id}",
                )
            except ContextUnavailableError as exc:
                return await self._reject_predispatch(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    reason=str(exc),
                    code=exc.code,
                )

            # Dispatch boundary.
            try:
                await self._fault_action(
                    ctx,
                    FaultPoint.BEFORE_DISPATCH.value,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
            except SimulatedCrash:
                raise
            except ExecutionCancelledError as exc:
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            except (InjectedFaultError, ExecutionTimeoutError) as exc:
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue

            await self._append_journal(
                ctx,
                event_type=JournalEventType.TASK_DISPATCHED,
                payload_hash=input_hash,
                details={
                    "task_id": task.task_id,
                    "step_id": step.step_id,
                    "attempt": attempt,
                    "capability": step.capability,
                    "capability_version": step.capability_version,
                    "agent_id": agent_id,
                    "input_hash": input_hash,
                    "context_hash": context.assembly_hash,
                },
                task_id=task.task_id,
                step_id=step.step_id,
                attempt=attempt,
            )
            await self._transition_task(
                ctx, lifecycle, TaskState.DISPATCHED, "contract_and_context_validated"
            )
            token = ctx.guard.activate(
                run_id=ctx.run_id, task_id=task.task_id, attempt=attempt
            )
            await self._transition_task(
                ctx, lifecycle, TaskState.RUNNING, "invocation_started"
            )
            try:
                await self._fault_action(
                    ctx,
                    FaultPoint.AFTER_DISPATCH.value,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
            except SimulatedCrash:
                raise
            except ExecutionCancelledError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            except (InjectedFaultError, ExecutionTimeoutError) as exc:
                ctx.guard.invalidate(token)
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue

            # Invocation (or recorded control-replay outcome).
            recorded = self._attempt_outcome_from_recorded(
                ctx, task.task_id, attempt
            )
            raw_result: Any = None
            invocation_exception: str | None = None
            try:
                await self._fault_action(
                    ctx,
                    FaultPoint.PROVIDER_RESPONSE.value,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
                if recorded is not None:
                    ctx.recorded_outcomes.append(recorded)
                    if recorded.kind == "result" and recorded.result is not None:
                        raw_result = recorded.result
                    elif recorded.kind == "timeout":
                        raise ExecutionTimeoutError(
                            recorded.error_message or "Recorded provider timeout",
                            details={"attempt": attempt, "step_id": step.step_id},
                        )
                    elif recorded.kind == "cancelled":
                        raise ExecutionCancelledError(
                            recorded.error_message or "Recorded provider cancellation",
                            details={"attempt": attempt, "step_id": step.step_id},
                        )
                    elif recorded.kind == "malformed":
                        raw_result = recorded.malformed_payload
                    else:
                        invocation_exception = recorded.error_type or "RuntimeError"
                else:
                    if self.replay_mode:
                        raise ReplayMismatchError(
                            "Replay reached a dispatch with no recorded outcome",
                            details={
                                "task_id": task.task_id,
                                "attempt": attempt,
                            },
                        )
                    remaining_ms = (
                        workflow.budget.deadline_ms
                        - (self.monotonic_ms() - ctx.started_monotonic_ms)
                    )
                    timeout_ms = max(1, min(step.budget.deadline_ms, remaining_ms))
                    try:
                        raw_result = await self.execution_backend.execute(
                            agent=agent,
                            task=task,
                            context=context,
                            timeout_ms=timeout_ms,
                            cancel_event=ctx.cancel_event,
                        )
                    except ExecutionTimeoutError as exc:
                        ctx.recorded_outcomes.append(
                            RecordedAgentOutcome(
                                step_id=step.step_id,
                                task_id=task.task_id,
                                attempt=attempt,
                                kind="timeout",
                                error_type=type(exc).__name__,
                                error_message=str(exc),
                            )
                        )
                        raise
                    except ExecutionCancelledError as exc:
                        ctx.recorded_outcomes.append(
                            RecordedAgentOutcome(
                                step_id=step.step_id,
                                task_id=task.task_id,
                                attempt=attempt,
                                kind="cancelled",
                                error_type=type(exc).__name__,
                                error_message=str(exc),
                            )
                        )
                        raise
                    if isinstance(raw_result, AgentResult):
                        ctx.recorded_outcomes.append(
                            RecordedAgentOutcome(
                                step_id=step.step_id,
                                task_id=task.task_id,
                                attempt=attempt,
                                kind="result",
                                result=raw_result,
                            )
                        )
                    else:
                        ctx.recorded_outcomes.append(
                            RecordedAgentOutcome(
                                step_id=step.step_id,
                                task_id=task.task_id,
                                attempt=attempt,
                                kind="malformed",
                                malformed_payload=copy.deepcopy(raw_result),
                                error_type=type(raw_result).__name__,
                            )
                        )
            except SimulatedCrash:
                raise
            except ExecutionCancelledError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            except ExecutionTimeoutError as exc:
                ctx.guard.invalidate(token)
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue
            except InjectedFaultError as exc:
                ctx.guard.invalidate(token)
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue
            except ReplayMismatchError:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate arbitrary agent failure
                ctx.guard.invalidate(token)
                ctx.recorded_outcomes.append(
                    RecordedAgentOutcome(
                        step_id=step.step_id,
                        task_id=task.task_id,
                        attempt=attempt,
                        kind="exception",
                        error_type=type(exc).__name__,
                    )
                )
                failure = FailureInfo(
                    code="agent_exception",
                    message=f"Agent execution raised {type(exc).__name__}",
                    retryable=True,
                )
                if (
                    workflow.recovery.retry_on_agent_exception
                    and attempt < max_attempts
                ):
                    await self._attempt_failure(
                        ctx,
                        lifecycle,
                        task,
                        step,
                        "failed",
                        reason="agent_exception",
                        failure=failure,
                        handoff_reason="agent_exception",
                        input_hash=input_hash,
                        agent_id=agent_id,
                    )
                    await self._recovery_action(
                        ctx,
                        "retry",
                        reason="agent_exception",
                        task_id=task.task_id,
                        step_id=step.step_id,
                        attempt=attempt,
                    )
                    attempt += 1
                    continue
                status = workflow.recovery.exhausted_status
                terminal: RunOutcomeStatus = "held" if status == "held" else "failed"
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "held" if terminal == "held" else "failed",
                    reason="agent_exception",
                    failure=failure,
                    handoff_reason="agent_exception",
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status=terminal,
                    attempts=attempt,
                )
            if invocation_exception is not None:
                ctx.guard.invalidate(token)
                failure = FailureInfo(
                    code="agent_exception",
                    message=f"Agent execution raised {invocation_exception}",
                    retryable=True,
                )
                if (
                    workflow.recovery.retry_on_agent_exception
                    and attempt < max_attempts
                ):
                    await self._attempt_failure(
                        ctx,
                        lifecycle,
                        task,
                        step,
                        "failed",
                        reason="agent_exception",
                        failure=failure,
                        handoff_reason="agent_exception",
                        input_hash=input_hash,
                        agent_id=agent_id,
                    )
                    await self._recovery_action(
                        ctx,
                        "retry",
                        reason="agent_exception",
                        task_id=task.task_id,
                        step_id=step.step_id,
                        attempt=attempt,
                    )
                    attempt += 1
                    continue
                status = workflow.recovery.exhausted_status
                terminal = "held" if status == "held" else "failed"
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "held" if terminal == "held" else "failed",
                    reason="agent_exception",
                    failure=failure,
                    handoff_reason="agent_exception",
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status=terminal,
                    attempts=attempt,
                )

            # After agent result fault boundary.
            duplicate_flag = False
            try:
                action = await self._fault_action(
                    ctx,
                    FaultPoint.AFTER_AGENT_RESULT.value,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
                if action == FaultAction.DUPLICATE_RESULT.value:
                    duplicate_flag = True
            except SimulatedCrash:
                raise
            except ExecutionCancelledError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            except ExecutionTimeoutError as exc:
                ctx.guard.invalidate(token)
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue
            except InjectedFaultError as exc:
                ctx.guard.invalidate(token)
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue

            try:
                await self._fault_action(
                    ctx,
                    FaultPoint.BEFORE_RESULT_DELIVERY.value,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
            except SimulatedCrash:
                raise
            except ExecutionCancelledError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            except (ExecutionTimeoutError, InjectedFaultError) as exc:
                ctx.guard.invalidate(token)
                retry, outcome, lifecycle = await self._handle_dispatch_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    agent_id,
                    input_hash,
                    exc,
                    attempt,
                    max_attempts,
                    step_action_records,
                    state_commit_ids,
                )
                if not retry:
                    return outcome
                attempt += 1
                continue

            try:
                ctx.guard.accept(token)
            except StaleAttemptError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "failed",
                    reason="stale_attempt",
                    failure=failure,
                    handoff_reason="stale_attempt",
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="failed",
                    attempts=attempt,
                )

            result_outcome = await self._process_result(
                ctx=ctx,
                lifecycle=lifecycle,
                task=task,
                step=step,
                descriptor=descriptor,
                agent_id=agent_id,
                token=token,
                raw_result=raw_result,
                input_hash=input_hash,
                attempt=attempt,
                max_attempts=max_attempts,
                duplicate_flag=duplicate_flag,
                state_commit_ids=state_commit_ids,
                step_action_records=step_action_records,
            )
            if result_outcome is not None:
                return result_outcome
            # result_outcome None means retryable attempt closed; continue loop.
            attempt += 1
        failure = FailureInfo(
            code="attempts_exhausted", message="Task exhausted configured attempts"
        )
        return _StepOutcome(
            ok=False, failure=failure, terminal_status="failed", attempts=max_attempts
        )

    async def _reject_predispatch(
        self,
        ctx: _RunContext,
        lifecycle: TaskLifecycle,
        task: TaskContract,
        step: StepSpec,
        agent_id: str | None,
        input_hash: str,
        *,
        reason: str,
        code: str,
    ) -> _StepOutcome:
        handoff = self._make_handoff(
            task=task,
            step=step,
            agent_id=agent_id,
            attempt=lifecycle.attempt,
            contract_validated=False,
            result_validated=False,
            reason=reason,
            input_hash=input_hash,
        )
        await self._journal_handoff(ctx, handoff)
        await self._transition_task(
            ctx, lifecycle, TaskState.REJECTED, "pre_dispatch_validation_failed"
        )
        failure = FailureInfo(code=code, message=reason)
        return _StepOutcome(
            ok=False,
            failure=failure,
            terminal_status="failed",
            attempts=lifecycle.attempt,
        )

    async def _attempt_failure(
        self,
        ctx: _RunContext,
        lifecycle: TaskLifecycle,
        task: TaskContract,
        step: StepSpec,
        state: Literal["failed", "held", "cancelled", "timed_out"],
        *,
        reason: str,
        failure: FailureInfo,
        handoff_reason: str,
        input_hash: str,
        agent_id: str | None = None,
        output_hash: str | None = None,
        result_validated: bool = False,
        result_status: TaskStatus | None = None,
    ) -> TaskLifecycle:
        handoff = self._make_handoff(
            task=task,
            step=step,
            agent_id=agent_id,
            attempt=lifecycle.attempt,
            contract_validated=True,
            result_validated=result_validated,
            reason=handoff_reason,
            input_hash=input_hash,
            output_hash=output_hash,
            result_status=result_status,
        )
        await self._journal_handoff(ctx, handoff)
        target = {
            "failed": TaskState.FAILED,
            "held": TaskState.HELD,
            "cancelled": TaskState.CANCELLED,
            "timed_out": TaskState.TIMED_OUT,
        }[state]
        if lifecycle.state is not target:
            await self._transition_task(ctx, lifecycle, target, reason)
        return lifecycle

    async def _recovery_action(
        self,
        ctx: _RunContext,
        action: str,
        *,
        reason: str,
        task_id: str | None = None,
        step_id: str | None = None,
        attempt: int | None = None,
        terminal_status: str | None = None,
    ) -> None:
        details = {
            "action": action,
            "reason": reason,
            "attempt": attempt,
            "terminal_status": terminal_status,
        }
        await self._append_journal(
            ctx,
            event_type=JournalEventType.RECOVERY_ACTION,
            actor="supervisor",
            payload_hash=canonical_hash(details),
            details=details,
            task_id=task_id,
            step_id=step_id,
            attempt=attempt,
        )

    async def _handle_dispatch_failure(
        self,
        ctx: _RunContext,
        lifecycle: TaskLifecycle,
        task: TaskContract,
        step: StepSpec,
        agent_id: str | None,
        input_hash: str,
        exc: Exception,
        attempt: int,
        max_attempts: int,
        step_action_records: list[ActionRecord],
        state_commit_ids: list[str],
    ) -> tuple[bool, _StepOutcome, TaskLifecycle]:
        workflow = ctx.workflow
        failure_code = getattr(exc, "code", "execution_error")
        if isinstance(exc, ExecutionTimeoutError):
            target_state = "timed_out"
            allow_retry = workflow.recovery.retry_on_timeout
        elif isinstance(exc, InjectedFaultError):
            target_state = (
                "timed_out"
                if exc.point == FaultPoint.AFTER_AGENT_RESULT.value
                else "failed"
            )
            allow_retry = workflow.recovery.retry_on_agent_exception
        else:
            target_state = "failed"
            allow_retry = workflow.recovery.retry_on_agent_exception
        failure = FailureInfo(code=failure_code, message=str(exc), retryable=allow_retry)
        await self._attempt_failure(
            ctx,
            lifecycle,
            task,
            step,
            target_state,  # type: ignore[arg-type]
            reason=failure_code,
            failure=failure,
            handoff_reason=failure_code,
            input_hash=input_hash,
            agent_id=agent_id,
        )
        if allow_retry and attempt < max_attempts:
            await self._recovery_action(
                ctx,
                "retry",
                reason=failure_code,
                task_id=task.task_id,
                step_id=step.step_id,
                attempt=attempt,
            )
            return (
                True,
                _StepOutcome(
                    ok=False,
                    failure=failure,
                    attempts=attempt,
                    action_records=tuple(step_action_records),
                    state_commit_ids=tuple(state_commit_ids),
                ),
                lifecycle,
            )
        status = workflow.recovery.exhausted_status
        terminal: RunOutcomeStatus = "held" if status == "held" else "failed"
        return (
            False,
            _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status=terminal,
                attempts=attempt,
                action_records=tuple(step_action_records),
                state_commit_ids=tuple(state_commit_ids),
            ),
            lifecycle,
        )

    async def _process_result(
        self,
        *,
        ctx: _RunContext,
        lifecycle: TaskLifecycle,
        task: TaskContract,
        step: StepSpec,
        descriptor: CapabilityDescriptor,
        agent_id: str,
        token: AttemptToken,
        raw_result: Any,
        input_hash: str,
        attempt: int,
        max_attempts: int,
        duplicate_flag: bool,
        state_commit_ids: list[str],
        step_action_records: list[ActionRecord],
    ) -> _StepOutcome | None:
        workflow = ctx.workflow
        await self._transition_task(
            ctx, lifecycle, TaskState.SUBMITTED, "result_received"
        )
        await self._transition_task(
            ctx, lifecycle, TaskState.VALIDATING, "result_validation_started"
        )
        is_agent_result = isinstance(raw_result, AgentResult)
        if is_agent_result:
            envelope_hash = canonical_hash(raw_result.model_dump(mode="json"))
        else:
            envelope_hash = canonical_hash({"non_agent_result": type(raw_result).__name__})
        await self._append_journal(
            ctx,
            event_type=JournalEventType.TASK_RESULT_RECORDED,
            payload_hash=envelope_hash,
            details={
                "task_id": task.task_id,
                "step_id": step.step_id,
                "attempt": attempt,
                "agent_id": agent_id,
                "envelope_type": "AgentResult" if is_agent_result else type(raw_result).__name__,
                "result_status": raw_result.status if is_agent_result else "malformed",
            },
            task_id=task.task_id,
            step_id=step.step_id,
            attempt=attempt,
        )
        if not is_agent_result:
            ctx.guard.invalidate(token)
            failure = FailureInfo(
                code="contract_validation_error",
                message="Agent returned a non-AgentResult envelope",
            )
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason="malformed_result_envelope",
                failure=failure,
                handoff_reason="non_agent_result",
                input_hash=input_hash,
                agent_id=agent_id,
            )
            if workflow.recovery.retry_on_malformed and attempt < max_attempts:
                await self._recovery_action(
                    ctx,
                    "retry",
                    reason="malformed_result",
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
                return None
            status = workflow.recovery.malformed_status
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held" if status == "held" else "failed",
                attempts=attempt,
            )

        envelope_class = ctx.deduplicator.classify(
            run_id=ctx.run_id,
            task_id=task.task_id,
            attempt=attempt,
            result=raw_result,
        )
        if envelope_class != "accepted":
            ctx.guard.invalidate(token)
            failure = FailureInfo(
                code=(
                    "duplicate_result"
                    if envelope_class == "duplicate"
                    else "conflicting_duplicate_result"
                ),
                message=f"Result envelope classified as {envelope_class}",
            )
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason=failure.code,
                failure=failure,
                handoff_reason=failure.code,
                input_hash=input_hash,
                agent_id=agent_id,
                result_status=raw_result.status,
            )
            return _StepOutcome(
                ok=False, failure=failure, terminal_status="failed", attempts=attempt
            )
        if duplicate_flag:
            second = ctx.deduplicator.classify(
                run_id=ctx.run_id,
                task_id=task.task_id,
                attempt=attempt,
                result=raw_result,
            )
            if second == "duplicate":
                await self._recovery_action(
                    ctx,
                    "suppress_duplicate",
                    reason="duplicate_result_delivery",
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
            else:
                ctx.guard.invalidate(token)
                failure = FailureInfo(
                    code="conflicting_duplicate_result",
                    message="Duplicate delivery conflicted with accepted envelope",
                )
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "failed",
                    reason=failure.code,
                    failure=failure,
                    handoff_reason=failure.code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                )
                return _StepOutcome(
                    ok=False, failure=failure, terminal_status="failed", attempts=attempt
                )

        try:
            result = self.validator.validate_result(
                task,
                agent_id=agent_id,
                descriptor=descriptor,
                result=raw_result,
            )
        except ContractValidationError as exc:
            ctx.guard.invalidate(token)
            failure = FailureInfo(code=exc.code, message=str(exc))
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason="result_validation_failed",
                failure=failure,
                handoff_reason="result_validation_failed",
                input_hash=input_hash,
                agent_id=agent_id,
                result_status=raw_result.status,
            )
            if workflow.recovery.retry_on_malformed and attempt < max_attempts:
                await self._recovery_action(
                    ctx,
                    "retry",
                    reason="malformed_result",
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
                return None
            status = workflow.recovery.malformed_status
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held" if status == "held" else "failed",
                attempts=attempt,
                state_commit_ids=tuple(state_commit_ids),
                action_records=tuple(step_action_records),
            )

        if result.status != "ok":
            ctx.guard.invalidate(token)
            failure = result.error or FailureInfo(
                code="agent_error", message="Agent returned non-ok result"
            )
            ctx.task_results.append(result)
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason=f"result_status_{result.status}",
                failure=failure,
                handoff_reason=failure.code,
                input_hash=input_hash,
                agent_id=agent_id,
                result_validated=True,
                result_status=result.status,
            )
            retryable = failure.retryable or result.status == "timeout"
            allow_retry = (
                result.status != "rejected"
                and result.status != "cancelled"
                and retryable
                and workflow.recovery.retry_on_retryable_failure
            )
            if allow_retry and attempt < max_attempts:
                await self._recovery_action(
                    ctx,
                    "retry",
                    reason=failure.code,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    attempt=attempt,
                )
                return None
            if result.status == "cancelled":
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                )
            if result.status == "rejected":
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="failed",
                    attempts=attempt,
                )
            status = workflow.recovery.exhausted_status
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held" if status == "held" else "failed",
                attempts=attempt,
            )

        # Budget accounting before committing any output/actions/state.
        if result.usage.total_tokens > task.budget.max_tokens:
            ctx.guard.invalidate(token)
            failure = FailureInfo(
                code="budget_exceeded",
                message="Task token budget exhausted",
            )
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason="budget_exceeded",
                failure=failure,
                handoff_reason="budget_exceeded",
                input_hash=input_hash,
                agent_id=agent_id,
                result_validated=True,
                result_status=result.status,
                output_hash=canonical_hash(result.output),
            )
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held",
                attempts=attempt,
                reconciliation=ReconciliationItem(
                    run_id=ctx.run_id,
                    task_id=task.task_id,
                    kind="budget_exceeded",
                    reason="Task token budget exhausted",
                ),
            )
        if ctx.tokens_used + result.usage.total_tokens > workflow.budget.max_tokens:
            ctx.guard.invalidate(token)
            failure = FailureInfo(
                code="budget_exceeded",
                message="Workflow token budget exhausted",
            )
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason="budget_exceeded",
                failure=failure,
                handoff_reason="budget_exceeded",
                input_hash=input_hash,
                agent_id=agent_id,
                result_validated=True,
                result_status=result.status,
                output_hash=canonical_hash(result.output),
            )
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held",
                attempts=attempt,
                reconciliation=ReconciliationItem(
                    run_id=ctx.run_id,
                    task_id=task.task_id,
                    kind="budget_exceeded",
                    reason="Workflow token budget exhausted",
                ),
            )
        if len(result.actions) > task.budget.max_tool_calls:
            ctx.guard.invalidate(token)
            failure = FailureInfo(
                code="budget_exceeded",
                message="Task tool-call budget exceeded",
            )
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason="tool_budget_exceeded",
                failure=failure,
                handoff_reason="tool_budget_exceeded",
                input_hash=input_hash,
                agent_id=agent_id,
                result_validated=True,
                result_status=result.status,
                output_hash=canonical_hash(result.output),
            )
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held",
                attempts=attempt,
                reconciliation=ReconciliationItem(
                    run_id=ctx.run_id,
                    task_id=task.task_id,
                    kind="tool_budget_exceeded",
                    reason="Task tool-call budget exceeded",
                ),
            )
        if ctx.tool_calls_used + len(result.actions) > workflow.budget.max_tool_calls:
            ctx.guard.invalidate(token)
            failure = FailureInfo(
                code="budget_exceeded",
                message="Workflow tool-call budget exceeded",
            )
            await self._attempt_failure(
                ctx,
                lifecycle,
                task,
                step,
                "failed",
                reason="tool_budget_exceeded",
                failure=failure,
                handoff_reason="tool_budget_exceeded",
                input_hash=input_hash,
                agent_id=agent_id,
                result_validated=True,
                result_status=result.status,
                output_hash=canonical_hash(result.output),
            )
            return _StepOutcome(
                ok=False,
                failure=failure,
                terminal_status="held",
                attempts=attempt,
                reconciliation=ReconciliationItem(
                    run_id=ctx.run_id,
                    task_id=task.task_id,
                    kind="tool_budget_exceeded",
                    reason="Workflow tool-call budget exceeded",
                ),
            )
        ctx.tokens_used += result.usage.total_tokens

        # Store the validated result as governed content and journal its hash/ref.
        result_content_id = await self.content_store.put(
            {"result": result.model_dump(mode="json")}
        )
        await self._append_journal(
            ctx,
            event_type=JournalEventType.TASK_RESULT_RECORDED,
            payload_hash=canonical_hash(result.output),
            details={
                "task_id": task.task_id,
                "step_id": step.step_id,
                "attempt": attempt,
                "agent_id": agent_id,
                "result_status": result.status,
                "output_hash": canonical_hash(result.output),
                "content_id": result_content_id,
                "validated": True,
            },
            task_id=task.task_id,
            step_id=step.step_id,
            attempt=attempt,
        )

        # Brokered actions (authorized, idempotent-keyed, recorded).
        for action_index, action in enumerate(result.actions):
            idempotency_key = compute_action_idempotency_key(
                run_id=ctx.run_id,
                task=task,
                action=action,
                action_index=action_index,
            )
            recorded_output = self.recorded_action_outputs.get(idempotency_key)

            async def _action_fault_hook(
                *,
                _task_task_id: str = task.task_id,
                _step_id: str = step.step_id,
                _attempt: int = attempt,
            ) -> None:
                await self._fault_action(
                    ctx,
                    FaultPoint.ACTION_EXECUTION.value,
                    task_id=_task_task_id,
                    step_id=_step_id,
                    attempt=_attempt,
                )

            try:
                record = await self.action_broker.execute(
                    run_id=ctx.run_id,
                    task=task,
                    descriptor=descriptor,
                    action=action,
                    action_index=action_index,
                    journal=self.journal,
                    content_store=self.content_store,
                    action_fault_hook=_action_fault_hook,
                    replay_mode=self.replay_mode,
                    replay_payload=(
                        recorded_output.payload
                        if recorded_output is not None
                        else None
                    ),
                )
            except ExecutionCancelledError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "cancelled",
                    reason=exc.code,
                    failure=failure,
                    handoff_reason=exc.code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="cancelled",
                    attempts=attempt,
                    action_records=tuple(step_action_records),
                )
            except ActionDeniedError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "failed",
                    reason="action_denied",
                    failure=failure,
                    handoff_reason="action_denied",
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="failed",
                    attempts=attempt,
                    action_records=tuple(step_action_records),
                )
            except ActionHeldError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "held",
                    reason="action_held",
                    failure=failure,
                    handoff_reason="action_held",
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="held",
                    attempts=attempt,
                    action_records=tuple(step_action_records),
                    reconciliation=ReconciliationItem(
                        run_id=ctx.run_id,
                        task_id=task.task_id,
                        kind="action_reconciliation",
                        reason=str(exc),
                    ),
                )
            except ActionError as exc:
                ctx.guard.invalidate(token)
                failure = FailureInfo(code=exc.code, message=str(exc))
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "failed",
                    reason="action_error",
                    failure=failure,
                    handoff_reason="action_error",
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="failed",
                    attempts=attempt,
                    action_records=tuple(step_action_records),
                )
            if not any(
                item.idempotency_key == record.idempotency_key
                for item in ctx.recorded_action_outputs
            ):
                if recorded_output is not None:
                    ctx.recorded_action_outputs.append(recorded_output)
                else:
                    action_payload = await self.content_store.get(record.content_id)
                    if action_payload is not None:
                        ctx.recorded_action_outputs.append(
                            RecordedActionOutput(
                                idempotency_key=record.idempotency_key,
                                action_id=record.action_id,
                                task_id=record.task_id,
                                attempt=record.attempt,
                                content_id=record.content_id,
                                output_hash=record.output_hash,
                                payload=action_payload,
                            )
                        )
            ctx.action_records.append(record)
            step_action_records.append(record)
            if record.status == "executed":
                ctx.tool_calls_used += 1

        # State proposals: sole State Manager commit path, idempotent by proposal id.
        for proposal_index, proposal in enumerate(result.state_proposals):
            if proposal.scope not in STATE_SCOPES:
                ctx.guard.invalidate(token)
                failure = FailureInfo(
                    code="state_scope_violation",
                    message=f"Unknown state scope {proposal.scope!r}",
                )
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "failed",
                    reason="state_scope_violation",
                    failure=failure,
                    handoff_reason="state_scope_violation",
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="failed",
                    attempts=attempt,
                )
            if not task.permitted_scope.allows_state_scope(proposal.scope):
                ctx.guard.invalidate(token)
                failure = FailureInfo(
                    code="state_scope_violation",
                    message=(
                        f"State proposal targets undeclared scope {proposal.scope!r}"
                    ),
                )
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    "failed",
                    reason="state_scope_violation",
                    failure=failure,
                    handoff_reason="state_scope_violation",
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status="failed",
                    attempts=attempt,
                    action_records=tuple(step_action_records),
                )
            scope_id = self._scope_id_for(
                workflow, proposal.scope, ctx.run_id, task.task_id
            )
            state_proposal = StateProposal(
                proposal_id=(
                    f"proposal_{ctx.run_id}_{task.task_id}_{attempt}_{proposal_index}"
                ),
                run_id=ctx.run_id,
                task_id=task.task_id,
                scope=proposal.scope,  # type: ignore[arg-type]
                scope_id=scope_id,
                expected_revision=proposal.expected_revision,
                changes=proposal.changes,
                provenance=proposal.provenance,
                actor=agent_id,
                causation_id=task.task_id,
            )
            try:
                commit = await self.state_manager.apply(state_proposal)
            except SimulatedCrash:
                raise
            except Exception as exc:  # noqa: BLE001 - contain storage/state failures
                ctx.guard.invalidate(token)
                code = getattr(exc, "code", "state_commit_failed")
                failure = FailureInfo(code=code, message=str(exc))
                terminal: RunOutcomeStatus = "held"
                state_name: Literal["failed", "held"] = "held"
                if isinstance(exc, InjectedFaultError):
                    terminal = "held"
                    state_name = "held"
                await self._attempt_failure(
                    ctx,
                    lifecycle,
                    task,
                    step,
                    state_name,
                    reason=code,
                    failure=failure,
                    handoff_reason=code,
                    input_hash=input_hash,
                    agent_id=agent_id,
                    result_validated=True,
                    result_status=result.status,
                    output_hash=canonical_hash(result.output),
                )
                return _StepOutcome(
                    ok=False,
                    failure=failure,
                    terminal_status=terminal,
                    attempts=attempt,
                    state_commit_ids=tuple(state_commit_ids),
                    action_records=tuple(step_action_records),
                    reconciliation=ReconciliationItem(
                        run_id=ctx.run_id,
                        task_id=task.task_id,
                        kind="state_commit_reconciliation",
                        reason=str(exc),
                    ),
                )
            state_commit_ids.append(commit.journal_event_id)

        ctx.guard.invalidate(token)
        await self._transition_task(
            ctx, lifecycle, TaskState.SUCCEEDED, "validated_and_committed"
        )
        output_hash = canonical_hash(result.output)
        handoff = self._make_handoff(
            task=task,
            step=step,
            agent_id=agent_id,
            attempt=attempt,
            contract_validated=True,
            result_validated=True,
            reason=None,
            input_hash=input_hash,
            output_hash=output_hash,
            result_status="ok",
        )
        await self._journal_handoff(ctx, handoff)
        ctx.task_results.append(result)
        return _StepOutcome(
            ok=True,
            output=result.output,
            result=result,
            attempts=attempt,
            state_commit_ids=tuple(state_commit_ids),
            action_records=tuple(step_action_records),
        )


__all__ = ["RuntimeSupervisor", "SupervisedRunResult"]
