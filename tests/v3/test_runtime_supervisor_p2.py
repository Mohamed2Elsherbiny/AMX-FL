"""P2 supervisor, action broker, crash-resume, and fault-suite tests."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import pytest

from amxfl.coordination import (
    ActionRequest,
    AgentResult,
    Budget,
    CapabilityRegistry,
    FailureInfo,
    PermittedScope,
    SideEffectClass,
    StateChangeProposal,
    StepOutputRef,
    StepSpec,
    TaskContract,
)
from amxfl.core.contracts import Provenance, TokenUsage
from amxfl.runtime import (
    ActionBroker,
    AttemptGuard,
    CheckpointNotFoundError,
    DeterministicFaultInjector,
    FaultPoint,
    InMemoryJournal,
    JournalEventDraft,
    JournalEventType,
    RecordedAgentOutcome,
    RuntimeSupervisor,
    SimulatedCrash,
    StaleAttemptError,
    replay_and_compare,
)
from amxfl.runtime.workflow import RecoveryPolicy, WorkflowSpec
from amxfl.state.models import StateProposal
from tests.v3.support import (
    CrashAgent,
    MalformedAgent,
    ScriptedAgent,
    SlowAgent,
    failed_result,
    make_descriptor,
)
from tests.v3.support.harness import standard_catalog

SCOPE = PermittedScope(state_scopes=("session",), actions=("notify",))
WIDE_SCOPE = PermittedScope(
    state_scopes=("session", "learner"), actions=("notify",)
)
STEP_BUDGET = Budget(
    deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=2
)
WF_BUDGET = Budget(
    deadline_ms=5000, max_tokens=2000, max_attempts=2, max_tool_calls=4
)


def _provenance(method: str = "unit") -> Provenance:
    return Provenance(
        kind="observed",
        source="test",
        method=method,
        confidence=0.9,
    )


def _result(
    task: TaskContract,
    agent_id: str,
    output: dict[str, Any],
    *,
    usage: TokenUsage | None = None,
    actions: Sequence[ActionRequest] = (),
    state_proposals: Sequence[StateChangeProposal] = (),
) -> AgentResult:
    return AgentResult(
        task_id=task.task_id,
        attempt=task.attempt,
        agent_id=agent_id,
        status="ok",
        output=output,
        usage=usage or TokenUsage(),
        actions=tuple(actions),
        state_proposals=tuple(state_proposals),
    )


def _step(
    step_id: str = "draft",
    capability: str = "draft",
    *,
    budget: Budget = STEP_BUDGET,
    permitted_scope: PermittedScope = SCOPE,
    structured_input: dict[str, Any] | None = None,
    input_refs: dict[str, StepOutputRef] | None = None,
    explicit_agent_id: str | None = None,
) -> StepSpec:
    resolved_input = (
        {}
        if input_refs
        else ({"text": "hello"} if structured_input is None else structured_input)
    )
    return StepSpec(
        step_id=step_id,
        capability=capability,
        capability_version="1.0.0",
        input_contract="text.in.v1",
        output_contract="text.out.v1",
        structured_input=resolved_input,
        input_refs=input_refs or {},
        budget=budget,
        permitted_scope=permitted_scope,
        explicit_agent_id=explicit_agent_id,
    )


def _workflow(
    steps: Sequence[StepSpec],
    *,
    budget: Budget = WF_BUDGET,
    permitted_scope: PermittedScope = SCOPE,
    state_scope_ids: dict[str, str] | None = None,
    required_state_scopes: Sequence[str] = (),
    redact_fields: dict[str, tuple[str, ...]] | None = None,
    recovery: RecoveryPolicy | None = None,
    policy_versions: dict[str, str] | None = None,
) -> WorkflowSpec:
    return WorkflowSpec(
        workflow_id="wf_p2",
        workflow_version="1.0.0",
        steps=tuple(steps),
        budget=budget,
        permitted_scope=permitted_scope,
        state_scope_ids=state_scope_ids or {},
        required_state_scopes=tuple(required_state_scopes),
        redact_fields=redact_fields or {},
        recovery=recovery or RecoveryPolicy(),
        policy_versions=(
            {"structural": "1.0.0"}
            if policy_versions is None
            else policy_versions
        ),
    )


def _register(
    registry: CapabilityRegistry,
    *,
    agent_id: str = "draft",
    capability: str | None = None,
    handler: Any,
    side_effect_class: SideEffectClass = "none",
    descriptor_scope: PermittedScope = SCOPE,
) -> ScriptedAgent:
    agent = ScriptedAgent(
        agent_id=agent_id,
        descriptor=make_descriptor(
            capability or agent_id,
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=descriptor_scope,
            side_effect_class=side_effect_class,
        ),
        handler=handler,
    )
    registry.register(agent)
    return agent


def _supervisor(
    registry: CapabilityRegistry,
    *,
    contracts: Any = None,
    fault_injector: Any = None,
    action_broker: ActionBroker | None = None,
) -> RuntimeSupervisor:
    return RuntimeSupervisor.create(
        registry=registry,
        contracts=contracts or standard_catalog(),
        fault_injector=fault_injector,
        action_broker=action_broker,
    )


async def test_supervised_run_commits_action_state_and_replays_deterministically() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    broker_calls: list[tuple[str, str]] = []

    def notify_handler(action: ActionRequest, task: TaskContract) -> dict[str, Any]:
        broker_calls.append((action.action_id, task.task_id))
        return {"delivered": True}

    _register(
        registry,
        agent_id="drafter",
        capability="draft",
        handler=lambda task, ctx: _result(
            task,
            "drafter",
            {"text": "draft-v1"},
            usage=TokenUsage(total_tokens=5),
            actions=(
                ActionRequest(
                    action_id="notify", parameters={"channel": "ops"}
                ),
            ),
        ),
        side_effect_class="external_idempotent",
    )
    _register(
        registry,
        agent_id="persister",
        capability="persist",
        handler=lambda task, ctx: _result(
            task,
            "persister",
            {"text": "saved"},
            state_proposals=(
                StateChangeProposal(
                    task_id=task.task_id,
                    scope="session",
                    expected_revision=0,
                    changes={"history": ["hello"]},
                    provenance=_provenance("state_proposal"),
                ),
            ),
        ),
        side_effect_class="state_proposal",
    )
    broker = ActionBroker(
        allowed_actions=("notify",), handlers={"notify": notify_handler}
    )
    supervisor = _supervisor(
        registry, contracts=contracts, action_broker=broker
    )
    workflow = _workflow(
        [
            _step("draft", "draft"),
            _step(
                "persist",
                "persist",
                input_refs={
                    "text": StepOutputRef(step_id="draft", field="text")
                },
            ),
        ],
        state_scope_ids={"session": "sess-1"},
    )
    result = await supervisor.run(
        workflow, run_id="run_happy", trace_id="trace_happy"
    )
    assert result.status == "completed"
    assert result.output == {"text": "saved"}
    assert result.failure is None
    assert len(result.handoffs) == 2
    assert all(item.contract_validated and item.result_validated for item in result.handoffs)
    assert [record.status for record in result.action_records] == ["executed"]
    assert len(broker_calls) == 1
    assert result.final_state[0].revision == 1
    assert result.final_state[0].value == {"history": ["hello"]}
    assert result.journal_seq > 0
    await supervisor.journal.verify_chain("run_happy")
    assert await supervisor.journal.verify_chain("run_happy")
    assert len(await supervisor.checkpoints.list("run_happy")) >= 2
    await supervisor.state_manager.verify_rebuild("run_happy")
    assert result.manifest.recorded_action_outputs
    assert result.manifest.recorded_outcomes

    replay_broker = ActionBroker(
        allowed_actions=("notify",),
        handlers={
            "notify": lambda action, task: (_ for _ in ()).throw(
                AssertionError("replay must not execute side-effecting handler")
            )
        },
    )
    report = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=contracts,
        action_broker=replay_broker,
    )
    assert report.matched, report.mismatches
    assert len(broker_calls) == 1


async def test_malformed_and_crashing_agents_fail_closed_with_replay_match() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    malformed = MalformedAgent(
        agent_id="malformed",
        descriptor=make_descriptor(
            "malformed",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=SCOPE,
        ),
    )
    crashing = CrashAgent(
        agent_id="crash",
        descriptor=make_descriptor(
            "crash",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=SCOPE,
        ),
        message="sensitive secret message",
    )
    registry.register(malformed)
    registry.register(crashing)

    supervisor = _supervisor(registry, contracts=contracts)
    malformed_result = await supervisor.run(
        _workflow([_step("bad", "malformed")], budget=WF_BUDGET),
        run_id="run_malformed",
        trace_id="trace_malformed",
    )
    assert malformed_result.status == "failed"
    assert malformed_result.failure is not None
    assert malformed_result.failure.code == "contract_validation_error"
    assert malformed_result.output is None
    assert not malformed_result.task_results
    assert malformed_result.final_state == ()
    assert await supervisor.journal.verify_chain("run_malformed")
    malformed_replay = await replay_and_compare(
        malformed_result,
        malformed_result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert malformed_replay.matched, malformed_replay.mismatches

    retry_budget = Budget(
        deadline_ms=5000, max_tokens=1000, max_attempts=2, max_tool_calls=2
    )
    crash_supervisor = _supervisor(registry, contracts=contracts)
    crash_result = await crash_supervisor.run(
        _workflow(
            [_step("crash", "crash", budget=retry_budget)],
            budget=WF_BUDGET,
        ),
        run_id="run_crash_agent",
        trace_id="trace_crash_agent",
    )
    assert crash_result.status == "failed"
    assert crash_result.failure is not None
    assert crash_result.failure.code == "agent_exception"
    assert "sensitive" not in crash_result.failure.message
    assert crashing.call_count == 2
    assert await crash_supervisor.journal.verify_chain("run_crash_agent")
    assert (
        sum(
            event.event_type == JournalEventType.RECOVERY_ACTION
            for event in crash_result.journal_events
        )
        == 1
    )
    crash_replay = await replay_and_compare(
        crash_result,
        crash_result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert crash_replay.matched, crash_replay.mismatches


async def test_retryable_agent_failure_recovers_on_bounded_retry() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    calls = {"count": 0}

    def handler(task: TaskContract, ctx: Any) -> AgentResult:
        calls["count"] += 1
        if calls["count"] == 1:
            return AgentResult(
                task_id=task.task_id,
                attempt=task.attempt,
                agent_id="flaky",
                status="failed",
                error=FailureInfo(
                    code="provider_rate_limited",
                    message="try later",
                    retryable=True,
                ),
            )
        return _result(task, "flaky", {"text": "recovered"})

    _register(
        registry,
        agent_id="flaky",
        capability="flaky",
        handler=handler,
    )
    retry_budget = Budget(
        deadline_ms=5000, max_tokens=1000, max_attempts=2, max_tool_calls=2
    )
    supervisor = _supervisor(registry, contracts=contracts)
    result = await supervisor.run(
        _workflow(
            [_step("flaky", "flaky", budget=retry_budget)],
            budget=WF_BUDGET,
        ),
        run_id="run_retry",
        trace_id="trace_retry",
    )
    assert result.status == "completed"
    assert result.output == {"text": "recovered"}
    assert calls["count"] == 2
    assert [handoff.attempt for handoff in result.handoffs] == [1, 2]
    assert result.handoffs[0].result_validated
    assert result.handoffs[1].result_validated
    assert any(
        event.event_type == JournalEventType.RECOVERY_ACTION
        and event.details.get("action") == "retry"
        for event in result.journal_events
    )
    replay = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert replay.matched, replay.mismatches


async def test_agent_timeout_cancels_and_exhausts_attempts_without_late_commit() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    slow = SlowAgent(
        agent_id="slow",
        descriptor=make_descriptor(
            "slow",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=SCOPE,
            side_effect_class="external_idempotent",
        ),
        delay_seconds=0.2,
        output={"text": "too late"},
    )
    registry.register(slow)
    timeout_budget = Budget(
        deadline_ms=15, max_tokens=1000, max_attempts=2, max_tool_calls=2
    )
    supervisor = _supervisor(registry, contracts=contracts)
    result = await supervisor.run(
        _workflow(
            [_step("slow", "slow", budget=timeout_budget)],
            budget=WF_BUDGET,
        ),
        run_id="run_timeout",
        trace_id="trace_timeout",
    )
    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "agent_timeout"
    assert result.output is None
    assert slow.call_count == 2
    assert not result.task_results
    assert result.final_state == ()
    assert len(result.handoffs) == 2
    assert all(handoff.attempt in (1, 2) for handoff in result.handoffs)
    assert all(handoff.result_validated is False for handoff in result.handoffs[:1])
    assert sum(
        event.event_type == JournalEventType.RECOVERY_ACTION
        for event in result.journal_events
    ) == 1
    recorded = result.manifest.recorded_outcomes
    assert len(recorded) == 2
    assert all(item.kind == "timeout" for item in recorded)
    replay = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert replay.matched, replay.mismatches


async def test_duplicate_result_delivery_is_suppressed_and_effect_committed_once() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="persister",
        capability="persist",
        handler=lambda task, ctx: _result(
            task,
            "persister",
            {"text": "done"},
            state_proposals=(
                StateChangeProposal(
                    task_id=task.task_id,
                    scope="session",
                    expected_revision=0,
                    changes={"history": ["once"]},
                    provenance=_provenance(),
                ),
            ),
        ),
        side_effect_class="state_proposal",
    )
    faults = DeterministicFaultInjector(
        {(FaultPoint.AFTER_AGENT_RESULT.value, 0): "duplicate_result"}
    )
    supervisor = _supervisor(registry, contracts=contracts, fault_injector=faults)
    result = await supervisor.run(
        _workflow(
            [_step("persist", "persist")],
            state_scope_ids={"session": "s1"},
        ),
        run_id="run_duplicate",
        trace_id="trace_duplicate",
    )
    assert result.status == "completed"
    assert result.output == {"text": "done"}
    state_events = [
        event
        for event in result.journal_events
        if event.event_type == JournalEventType.STATE_COMMITTED
    ]
    assert len(state_events) == 1
    assert result.final_state[0].revision == 1
    assert result.final_state[0].value == {"history": ["once"]}
    recovery_events = [
        event
        for event in result.journal_events
        if event.event_type == JournalEventType.RECOVERY_ACTION
    ]
    assert len(recovery_events) == 1
    assert recovery_events[0].details["action"] == "suppress_duplicate"
    assert any(
        event.event_type == JournalEventType.FAULT_INJECTED
        for event in result.journal_events
    )
    replay = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert replay.matched, replay.mismatches


async def test_state_revision_conflict_holds_without_overwrite_and_replays() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="persister",
        capability="persist",
        handler=lambda task, ctx: _result(
            task,
            "persister",
            {"text": "stale-write"},
            state_proposals=(
                StateChangeProposal(
                    task_id=task.task_id,
                    scope="session",
                    expected_revision=0,
                    changes={"history": ["stale"]},
                    provenance=_provenance(),
                ),
            ),
        ),
        side_effect_class="state_proposal",
    )
    supervisor = _supervisor(registry, contracts=contracts)
    await supervisor.state_manager.apply(
        StateProposal(
            proposal_id="seed-1",
            run_id="seed_run",
            task_id="seed_task",
            scope="session",
            scope_id="s1",
            expected_revision=0,
            changes={"history": ["seed"]},
            provenance=_provenance("seed"),
            actor="seed",
            causation_id="seed",
        )
    )
    result = await supervisor.run(
        _workflow(
            [_step("persist", "persist")],
            state_scope_ids={"session": "s1"},
        ),
        run_id="run_conflict",
        trace_id="trace_conflict",
    )
    assert result.status == "held"
    assert result.failure is not None
    assert result.failure.code == "state_revision_conflict"
    assert result.final_state[0].revision == 1
    assert result.final_state[0].value == {"history": ["seed"]}
    assert any(
        item.kind == "state_commit_reconciliation"
        for item in result.reconciliation_items
    )
    assert not any(
        event.event_type == JournalEventType.STATE_COMMITTED
        for event in result.journal_events
    )
    replay = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert replay.matched, replay.mismatches


async def test_cancellation_stops_inflight_attempt_and_rejects_late_result() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    slow = SlowAgent(
        agent_id="slow",
        descriptor=make_descriptor(
            "slow",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=SCOPE,
            side_effect_class="external_idempotent",
        ),
        delay_seconds=0.2,
        output={"text": "late result"},
    )
    registry.register(slow)
    supervisor = _supervisor(registry, contracts=contracts)
    cancel_event = asyncio.Event()
    task = asyncio.create_task(
        supervisor.run(
            _workflow([_step("slow", "slow")]),
            run_id="run_cancel_inflight",
            trace_id="trace_cancel_inflight",
            cancel_event=cancel_event,
        )
    )
    await asyncio.sleep(0.01)
    cancel_event.set()
    result = await asyncio.wait_for(task, timeout=1.0)
    assert result.status == "cancelled"
    assert result.failure is not None
    assert result.failure.code == "agent_cancelled"
    assert result.output is None
    assert not result.task_results
    assert result.final_state == ()
    assert slow.call_count == 1
    assert len(result.manifest.recorded_outcomes) == 1
    assert result.manifest.recorded_outcomes[0].kind == "cancelled"
    replay = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert replay.matched, replay.mismatches

    registry2 = CapabilityRegistry()
    called = _register(
        registry2,
        agent_id="draft",
        handler=lambda task, ctx: _result(task, "draft", {"text": "never"}),
    )
    cancel_faults = DeterministicFaultInjector(
        {(FaultPoint.CANCELLATION.value, 0): "cancel"}
    )
    cancel_supervisor = _supervisor(
        registry2, contracts=contracts, fault_injector=cancel_faults
    )
    cancelled = await cancel_supervisor.run(
        _workflow([_step("draft", "draft")]),
        run_id="run_cancel_fault",
        trace_id="trace_cancel_fault",
    )
    assert cancelled.status == "cancelled"
    assert cancelled.failure is not None
    assert called.call_count == 0


@pytest.mark.parametrize(
    "point",
    [
        FaultPoint.AFTER_DISPATCH.value,
        FaultPoint.AFTER_AGENT_RESULT.value,
        FaultPoint.BEFORE_RESULT_DELIVERY.value,
        FaultPoint.BEFORE_STATE_COMMIT.value,
        FaultPoint.AFTER_JOURNAL_APPEND.value,
        FaultPoint.AFTER_STATE_COMMIT.value,
    ],
)
async def test_crash_at_boundaries_resumes_without_duplicate_state_commit(
    point: str,
) -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    calls = {"count": 0}
    agent_id = f"persister-{point}"

    def handler(task: TaskContract, ctx: Any) -> AgentResult:
        calls["count"] += 1
        return _result(
            task,
            agent_id,
            {"text": "done"},
            state_proposals=(
                StateChangeProposal(
                    task_id=task.task_id,
                    scope="session",
                    expected_revision=0,
                    changes={"history": ["committed"]},
                    provenance=_provenance(),
                ),
            ),
        )

    _register(
        registry,
        agent_id=agent_id,
        capability="persist",
        handler=handler,
        side_effect_class="state_proposal",
    )
    faults = DeterministicFaultInjector({(point, 0): "crash"})
    supervisor = _supervisor(registry, contracts=contracts, fault_injector=faults)
    workflow = _workflow(
        [_step("persist", "persist")],
        state_scope_ids={"session": "s1"},
    )
    run_id = f"run_crash_{point}"
    with pytest.raises(SimulatedCrash):
        await supervisor.run(workflow, run_id=run_id, trace_id=f"trace_{point}")
    resumed = await supervisor.resume(run_id)
    assert resumed.status == "completed", (point, resumed.failure)
    assert resumed.output == {"text": "done"}
    assert calls["count"] >= 1
    state_events = [
        event
        for event in resumed.journal_events
        if event.event_type == JournalEventType.STATE_COMMITTED
    ]
    assert len(state_events) == 1
    assert len(resumed.final_state) == 1
    assert resumed.final_state[0].revision == 1
    assert resumed.final_state[0].value == {"history": ["committed"]}
    assert await supervisor.journal.verify_chain(run_id)
    await supervisor.state_manager.verify_rebuild(run_id)


async def test_crash_after_non_idempotent_action_holds_for_reconciliation() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    effects = {"count": 0}

    def action_handler(action: ActionRequest, task: TaskContract) -> dict[str, Any]:
        effects["count"] += 1
        raise SimulatedCrash("after_side_effect", 0)

    _register(
        registry,
        agent_id="external",
        capability="external",
        handler=lambda task, ctx: _result(
            task,
            "external",
            {"text": "requested"},
            actions=(ActionRequest(action_id="notify", parameters={"x": 1}),),
        ),
        side_effect_class="external_non_idempotent",
    )
    broker = ActionBroker(
        allowed_actions=("notify",), handlers={"notify": action_handler}
    )
    supervisor = _supervisor(
        registry, contracts=contracts, action_broker=broker
    )
    workflow = _workflow([_step("external", "external")])
    with pytest.raises(SimulatedCrash):
        await supervisor.run(
            workflow,
            run_id="run_noni",
            trace_id="trace_noni",
        )
    assert effects["count"] == 1
    resumed = await supervisor.resume("run_noni")
    assert resumed.status == "held"
    assert resumed.failure is not None
    assert resumed.failure.code == "action_held"
    assert effects["count"] == 1
    assert any(
        item.kind == "action_reconciliation"
        for item in resumed.reconciliation_items
    )
    assert await supervisor.journal.verify_chain("run_noni")


@pytest.mark.parametrize(
    ("point", "event_index", "expected_code", "expected_status"),
    [
        (FaultPoint.CHECKPOINT_WRITE.value, 0, "injected_fault", "failed"),
        (FaultPoint.CHECKPOINT_WRITE.value, 1, "checkpoint_write_failed", "failed"),
        (FaultPoint.JOURNAL_APPEND.value, 0, "injected_fault", "failed"),
    ],
)
async def test_checkpoint_and_journal_faults_fail_closed_consistently(
    point: str, event_index: int, expected_code: str, expected_status: str
) -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="drafter",
        capability="draft",
        handler=lambda task, ctx: _result(task, "drafter", {"text": "ok"}),
    )
    faults = DeterministicFaultInjector({(point, event_index): "fail"})
    supervisor = _supervisor(registry, contracts=contracts, fault_injector=faults)
    result = await supervisor.run(
        _workflow([_step("draft", "draft")]),
        run_id=f"run_{point}_{event_index}",
        trace_id="trace_fault",
    )
    assert result.status == expected_status
    assert result.failure is not None
    assert result.failure.code == expected_code
    assert await supervisor.journal.verify_chain(result.run_id)
    await supervisor.state_manager.verify_rebuild(result.run_id)


async def test_state_commit_and_policy_faults_fail_closed() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="persister",
        capability="persist",
        handler=lambda task, ctx: _result(
            task,
            "persister",
            {"text": "done"},
            state_proposals=(
                StateChangeProposal(
                    task_id=task.task_id,
                    scope="session",
                    expected_revision=0,
                    changes={"history": ["uncommitted"]},
                    provenance=_provenance(),
                ),
            ),
        ),
        side_effect_class="state_proposal",
    )
    workflow = _workflow(
        [_step("persist", "persist")],
        state_scope_ids={"session": "s1"},
    )

    state_faults = DeterministicFaultInjector(
        {(FaultPoint.BEFORE_STATE_COMMIT.value, 0): "fail"}
    )
    state_supervisor = _supervisor(
        registry, contracts=contracts, fault_injector=state_faults
    )
    state_result = await state_supervisor.run(
        workflow, run_id="run_state_fault", trace_id="trace_state_fault"
    )
    assert state_result.status == "held"
    assert state_result.failure is not None
    assert state_result.failure.code == "injected_fault"
    assert state_result.final_state == ()
    assert any(
        item.kind == "state_commit_reconciliation"
        for item in state_result.reconciliation_items
    )
    assert await state_supervisor.journal.verify_chain("run_state_fault")

    policy_faults = DeterministicFaultInjector(
        {(FaultPoint.POLICY_EVALUATION.value, 0): "fail"}
    )
    policy_supervisor = _supervisor(
        registry, contracts=contracts, fault_injector=policy_faults
    )
    policy_result = await policy_supervisor.run(
        workflow, run_id="run_policy_fault", trace_id="trace_policy_fault"
    )
    assert policy_result.status == "failed"
    assert policy_result.failure is not None
    assert policy_result.failure.code == "injected_fault"
    assert policy_result.handoffs == ()
    assert policy_result.final_state == ()

    for policy_versions in ({}, {"structural": "9.9.9"}):
        supervisor = _supervisor(registry, contracts=contracts)
        invalid = await supervisor.run(
            _workflow(
                [_step("persist", "persist")],
                state_scope_ids={"session": "s1"},
                policy_versions=dict(policy_versions),
            ),
            run_id="run_bad_policy",
            trace_id="trace_bad_policy",
        )
        assert invalid.status == "failed"
        assert invalid.failure is not None
        assert invalid.failure.code == "policy_unavailable"
        assert invalid.handoffs == ()


async def test_budget_and_deadline_exhaustion_stop_before_dispatch() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="over_tokens",
        capability="over_tokens",
        handler=lambda task, ctx: _result(
            task,
            "over_tokens",
            {"text": "done"},
            usage=TokenUsage(total_tokens=50),
        ),
    )
    token_step_budget = Budget(
        deadline_ms=5000, max_tokens=10, max_attempts=1, max_tool_calls=2
    )
    token_supervisor = _supervisor(registry, contracts=contracts)
    token_result = await token_supervisor.run(
        _workflow(
            [_step("over_tokens", "over_tokens", budget=token_step_budget)],
            budget=WF_BUDGET,
        ),
        run_id="run_token_budget",
        trace_id="trace_token_budget",
    )
    assert token_result.status == "held"
    assert token_result.failure is not None
    assert token_result.failure.code == "budget_exceeded"
    assert token_result.output is None
    assert any(
        item.kind == "budget_exceeded"
        for item in token_result.reconciliation_items
    )
    token_replay = await replay_and_compare(
        token_result,
        token_result.manifest,
        registry=registry,
        contracts=contracts,
    )
    assert token_replay.matched, token_replay.mismatches

    registry2 = CapabilityRegistry()
    broker_calls = {"count": 0}

    def action_handler(action: ActionRequest, task: TaskContract) -> dict[str, Any]:
        broker_calls["count"] += 1
        return {"delivered": True}

    _register(
        registry2,
        agent_id="too_many_actions",
        capability="too_many_actions",
        handler=lambda task, ctx: _result(
            task,
            "too_many_actions",
            {"text": "done"},
            actions=(
                ActionRequest(action_id="notify", parameters={"n": 1}),
                ActionRequest(action_id="notify", parameters={"n": 2}),
            ),
        ),
        side_effect_class="external_idempotent",
    )
    tool_step_budget = Budget(
        deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=1
    )
    tool_supervisor = _supervisor(
        registry2,
        contracts=contracts,
        action_broker=ActionBroker(
            allowed_actions=("notify",), handlers={"notify": action_handler}
        ),
    )
    tool_result = await tool_supervisor.run(
        _workflow(
            [_step("too_many_actions", "too_many_actions", budget=tool_step_budget)],
            budget=WF_BUDGET,
        ),
        run_id="run_tool_budget",
        trace_id="trace_tool_budget",
    )
    assert tool_result.status == "held"
    assert tool_result.failure is not None
    assert tool_result.failure.code == "budget_exceeded"
    assert broker_calls["count"] == 0
    assert any(
        item.kind == "tool_budget_exceeded"
        for item in tool_result.reconciliation_items
    )

    registry3 = CapabilityRegistry()
    clock_ms = {"now": 0}
    first = _register(
        registry3,
        agent_id="first",
        capability="first",
        handler=lambda task, ctx: (
            clock_ms.__setitem__("now", clock_ms["now"] + 100)
            or _result(task, "first", {"text": "first"})
        ),
    )
    second = _register(
        registry3,
        agent_id="second",
        capability="second",
        handler=lambda task, ctx: _result(task, "second", {"text": "second"}),
    )
    deadline_budget = Budget(
        deadline_ms=50, max_tokens=1000, max_attempts=1, max_tool_calls=2
    )
    deadline_supervisor = RuntimeSupervisor.create(
        registry=registry3,
        contracts=contracts,
        monotonic_ms=lambda: clock_ms["now"],
        action_broker=None,
        fault_injector=None,
        snapshots=None,
        journal=None,
        content_store=None,
        checkpoints=None,
    )
    deadline_result = await deadline_supervisor.run(
        _workflow(
            [
                _step("first", "first", budget=deadline_budget),
                _step("second", "second", budget=deadline_budget),
            ],
            budget=deadline_budget,
        ),
        run_id="run_deadline",
        trace_id="trace_deadline",
    )
    assert deadline_result.status == "held"
    assert deadline_result.failure is not None
    assert deadline_result.failure.code == "deadline_exceeded"
    assert first.call_count == 1
    assert second.call_count == 0
    assert len(deadline_result.handoffs) == 1


async def test_invalid_scope_handoff_and_missing_or_ambiguous_capability_reject() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="agent_a",
        capability="draft",
        handler=lambda task, ctx: _result(task, "agent_a", {"text": "a"}),
    )
    _register(
        registry,
        agent_id="agent_b",
        capability="draft",
        handler=lambda task, ctx: _result(task, "agent_b", {"text": "b"}),
    )
    supervisor = _supervisor(registry, contracts=contracts)
    ambiguous = await supervisor.run(
        _workflow([_step("draft", "draft")]),
        run_id="run_ambiguous",
        trace_id="trace_ambiguous",
    )
    assert ambiguous.status == "failed"
    assert ambiguous.failure is not None
    assert ambiguous.failure.code == "ambiguous_capability"
    assert ambiguous.handoffs
    assert ambiguous.handoffs[0].contract_validated is False
    assert ambiguous.handoffs[0].result_validated is False
    assert not ambiguous.task_results

    bound_supervisor = _supervisor(registry, contracts=contracts)
    bound = await bound_supervisor.run(
        _workflow([_step("draft", "draft", explicit_agent_id="agent_a")]),
        run_id="run_bound",
        trace_id="trace_bound",
    )
    assert bound.status == "completed"
    assert bound.output == {"text": "a"}

    missing = await supervisor.run(
        _workflow([_step("missing", "missing")]),
        run_id="run_missing_capability",
        trace_id="trace_missing",
    )
    assert missing.status == "failed"
    assert missing.failure is not None
    assert missing.failure.code == "capability_not_found"
    assert missing.handoffs[0].contract_validated is False

    invalid_input = await _supervisor(
        registry, contracts=contracts
    ).run(
        _workflow(
            [
                _step(
                    "draft",
                    "draft",
                    explicit_agent_id="agent_a",
                    structured_input={"unexpected": "field"},
                )
            ]
        ),
        run_id="run_invalid_input",
        trace_id="trace_invalid_input",
    )
    assert invalid_input.status == "failed"
    assert invalid_input.failure is not None
    assert invalid_input.failure.code == "contract_validation_error"
    assert invalid_input.handoffs[0].contract_validated is False

    scope_expansion = await _supervisor(
        registry, contracts=contracts
    ).run(
        _workflow(
            [_step("draft", "draft", permitted_scope=WIDE_SCOPE)],
            permitted_scope=SCOPE,
        ),
        run_id="run_scope_expansion",
        trace_id="trace_scope_expansion",
    )
    assert scope_expansion.status == "failed"
    assert scope_expansion.failure is not None
    assert scope_expansion.failure.code == "contract_validation_error"
    assert scope_expansion.handoffs == ()

    registry2 = CapabilityRegistry()
    _register(
        registry2,
        agent_id="draft",
        handler=lambda task, ctx: _result(task, "draft", {"text": "first"}),
    )
    second = _register(
        registry2,
        agent_id="second",
        capability="second",
        handler=lambda task, ctx: _result(task, "second", {"text": "second"}),
    )
    binding = await _supervisor(registry2, contracts=contracts).run(
        _workflow(
            [
                _step("draft", "draft"),
                _step(
                    "second",
                    "second",
                    input_refs={
                        "text": StepOutputRef(step_id="draft", field="missing")
                    },
                ),
            ]
        ),
        run_id="run_binding",
        trace_id="trace_binding",
    )
    assert binding.status == "failed"
    assert binding.failure is not None
    assert binding.failure.code == "input_binding_failed"
    assert second.call_count == 0


async def test_redaction_and_context_scope_leak_fail_closed() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    observed: list[Any] = []

    def redaction_handler(task: TaskContract, ctx: Any) -> AgentResult:
        observed.append(ctx)
        return _result(task, "reader", {"text": "ok"})

    _register(registry, agent_id="reader", handler=redaction_handler)
    supervisor = _supervisor(registry, contracts=contracts)
    await supervisor.state_manager.apply(
        StateProposal(
            proposal_id="seed-session",
            run_id="seed_run",
            task_id="seed",
            scope="session",
            scope_id="s1",
            expected_revision=0,
            changes={"history": ["turn-1"], "pii": "pii-secret"},
            provenance=_provenance("seed"),
            actor="seed",
        )
    )
    await supervisor.state_manager.apply(
        StateProposal(
            proposal_id="seed-learner",
            run_id="seed_run",
            task_id="seed",
            scope="learner",
            scope_id="l1",
            expected_revision=0,
            changes={"name": "Secret Name", "pii": "learner-secret"},
            provenance=_provenance("seed"),
            actor="seed",
        )
    )
    redacted = await supervisor.run(
        _workflow(
            [_step("read", "reader")],
            permitted_scope=WIDE_SCOPE,
            state_scope_ids={"session": "s1", "learner": "l1"},
            redact_fields={"session": ("pii",)},
        ),
        run_id="run_redaction",
        trace_id="trace_redaction",
    )
    assert redacted.status == "completed"
    context = observed[0]
    assert context.has_scope("session")
    assert not context.has_scope("learner")
    assert context.get("session", "history") == ["turn-1"]
    assert context.get("session", "pii") is None
    assert context.get("learner", "name") is None
    assert any(
        item.scope == "session"
        and item.key == "pii"
        and item.reason == "field_redacted"
        for item in context.exclusions
    )
    serialized_journal = json.dumps(
        [event.model_dump(mode="json") for event in redacted.journal_events]
    )
    for secret in ("pii-secret", "learner-secret", "Secret Name", "turn-1"):
        assert secret not in serialized_journal

    required = await supervisor.run(
        _workflow(
            [_step("read", "reader", permitted_scope=SCOPE)],
            permitted_scope=WIDE_SCOPE,
            state_scope_ids={"session": "s1", "learner": "l1"},
            required_state_scopes=("learner",),
        ),
        run_id="run_scope_leak",
        trace_id="trace_scope_leak",
    )
    assert required.status == "failed"
    assert required.failure is not None
    assert required.failure.code == "context_unavailable"
    assert required.handoffs[0].contract_validated is False
    assert len(observed) == 1

    missing = await supervisor.run(
        _workflow(
            [_step("read", "reader")],
            state_scope_ids={"session": "missing"},
            required_state_scopes=("session",),
        ),
        run_id="run_missing_context",
        trace_id="trace_missing_context",
    )
    assert missing.status == "failed"
    assert missing.failure is not None
    assert missing.failure.code == "context_unavailable"
    assert missing.handoffs == ()


async def test_action_faults_fail_closed_and_replay_without_reexecution() -> None:
    contracts = standard_catalog()

    def make_registry(calls: dict[str, int]) -> CapabilityRegistry:
        registry = CapabilityRegistry()

        def safe_action(action: ActionRequest, task: TaskContract) -> dict[str, Any]:
            calls["count"] += 1
            return {"delivered": True}

        _register(
            registry,
            agent_id="external",
            capability="external",
            handler=lambda task, ctx: _result(
                task,
                "external",
                {"text": "requested"},
                actions=(ActionRequest(action_id="notify", parameters={"x": 1}),),
            ),
            side_effect_class="external_idempotent",
        )
        return registry

    fail_calls = {"count": 0}
    fail_registry = make_registry(fail_calls)
    fail_faults = DeterministicFaultInjector(
        {(FaultPoint.ACTION_EXECUTION.value, 0): "fail"}
    )
    fail_supervisor = _supervisor(
        fail_registry,
        contracts=contracts,
        fault_injector=fail_faults,
        action_broker=ActionBroker(
            allowed_actions=("notify",),
            handlers={
                "notify": lambda action, task: (_ for _ in ()).throw(
                    AssertionError("faulted action must not invoke handler")
                )
            },
        ),
    )
    failed = await fail_supervisor.run(
        _workflow([_step("external", "external")]),
        run_id="run_action_fail",
        trace_id="trace_action_fail",
    )
    assert failed.status == "failed"
    assert failed.failure is not None
    assert failed.failure.code == "action_error"
    assert fail_calls["count"] == 0
    assert failed.manifest.recorded_action_outputs == ()
    assert any(
        event.event_type == JournalEventType.ACTION_HELD
        for event in failed.journal_events
    )
    replay = await replay_and_compare(
        failed,
        failed.manifest,
        registry=fail_registry,
        contracts=contracts,
        action_broker=ActionBroker(allowed_actions=("notify",)),
    )
    assert replay.matched, replay.mismatches

    cancel_calls = {"count": 0}
    cancel_registry = make_registry(cancel_calls)
    cancel_faults = DeterministicFaultInjector(
        {(FaultPoint.ACTION_EXECUTION.value, 0): "cancel"}
    )
    cancel_supervisor = _supervisor(
        cancel_registry,
        contracts=contracts,
        fault_injector=cancel_faults,
        action_broker=ActionBroker(
            allowed_actions=("notify",),
            handlers={
                "notify": lambda action, task: (_ for _ in ()).throw(
                    AssertionError("cancelled action must not invoke handler")
                )
            },
        ),
    )
    cancelled = await cancel_supervisor.run(
        _workflow([_step("external", "external")]),
        run_id="run_action_cancel",
        trace_id="trace_action_cancel",
    )
    assert cancelled.status == "cancelled"
    assert cancelled.failure is not None
    assert cancelled.failure.code == "agent_cancelled"
    assert cancel_calls["count"] == 0
    assert (
        await cancel_supervisor.journal.verify_chain("run_action_cancel")
    )


async def test_missing_recorded_outcome_fails_replay_and_completed_resume_skips() -> None:
    contracts = standard_catalog()
    registry = CapabilityRegistry()
    calls = {"count": 0}

    def handler(task: TaskContract, ctx: Any) -> AgentResult:
        calls["count"] += 1
        return _result(task, "draft", {"text": "ok"})

    _register(registry, agent_id="draft", handler=handler)
    supervisor = _supervisor(registry, contracts=contracts)
    workflow = _workflow([_step("draft", "draft")])
    original = await supervisor.run(
        workflow, run_id="run_replay_missing", trace_id="trace_replay"
    )
    assert original.status == "completed"
    assert calls["count"] == 1
    resumed = await supervisor.resume("run_replay_missing")
    assert resumed.status == "completed"
    assert resumed.output == {"text": "ok"}
    assert calls["count"] == 1

    tampered_manifest = original.manifest.model_copy(
        update={"recorded_outcomes": ()}
    )
    report = await replay_and_compare(
        original,
        tampered_manifest,
        registry=registry,
        contracts=contracts,
    )
    assert not report.matched
    assert report.replay_result.status == "failed"
    assert report.replay_result.failure is not None
    assert report.replay_result.failure.code == "replay_mismatch"


async def test_journal_corruption_checkpoint_absence_and_attempt_guard() -> None:
    journal = InMemoryJournal()
    draft = JournalEventDraft(
        event_id="evt_fixed",
        run_id="run_journal",
        event_type=JournalEventType.RUN_TRANSITION,
        payload_hash="hash_1",
        details={"to": "validating"},
    )
    event = await journal.append(draft)
    assert await journal.verify_chain("run_journal")
    tampered = event.model_copy(update={"payload_hash": "tampered"})
    journal._events["run_journal"] = [tampered]
    assert not await journal.verify_chain("run_journal")

    contracts = standard_catalog()
    registry = CapabilityRegistry()
    _register(
        registry,
        agent_id="draft",
        handler=lambda task, ctx: _result(task, "draft", {"text": "ok"}),
    )
    supervisor = _supervisor(registry, contracts=contracts)
    with pytest.raises(CheckpointNotFoundError):
        await supervisor.resume("run_never_started")

    guard = AttemptGuard()
    token = guard.activate(run_id="run_g", task_id="task_g", attempt=1)
    guard.invalidate(token)
    with pytest.raises(StaleAttemptError):
        guard.accept(token)
    assert not guard.is_active(token)

    recorded = RecordedAgentOutcome(
        step_id="draft",
        task_id="task_g",
        attempt=1,
        kind="result",
    )
    assert recorded.step_id == "draft"

    # Ensure the failure helper remains typed and available for mock scripts.
    task = TaskContract(
        task_id="task_helper",
        workflow_run_id="run_helper",
        step_id="draft",
        capability="draft",
        capability_version="1.0.0",
        input_contract="text.in.v1",
        output_contract="text.out.v1",
        structured_input={"text": "hello"},
        budget=STEP_BUDGET,
        permitted_scope=SCOPE,
        trace_id="trace_helper",
    )
    failure = failed_result("draft", task)
    assert failure.agent_id == "draft"
    assert failure.status == "failed"
