"""Deterministic E0–E4 experiment runners for the P5 comparative suite.

Runners execute the same S1 scenario task set under each configuration and return
``ScenarioRunResult`` values with deterministic metrics. No wall-clock time, network
calls, or model-backed agents are used; S1 is fully offline and reproducible.

Configuration mapping onto the v3 runtime:

* **E0** — direct single-agent invocation: no orchestration, validation, policy,
  state, or trace.
* **E1** — single-agent workflow through ``RuntimeSupervisor`` with input/output
  validation, static structural gate, bounded recovery, state update, and trace.
* **E2** — uncoordinated multi-agent sandbox baseline (experimental; not a runtime
  mode). Agents relay raw outputs without validated handoffs or lifecycle. Side
  effects are simulated in an in-memory sandbox and never committed to framework
  state.
* **E3** — coordinated agents with static+contextual policies through the full
  runtime substrate (adaptive policy disabled).
* **E4** — E3 plus the adaptive policy layer (evidence-based selection with
  uncertainty-aware hold).

Ablations A1–A9 reuse these runners with mechanism toggles; see
``amxfl.experiments.ablations``.
"""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, cast

from amxfl.coordination.agent import CapabilityAgent
from amxfl.coordination.contracts import (
    ActionRequest,
    AgentResult,
    Budget,
    FailureInfo,
    HandoffRecord,
    StateChangeProposal,
    TaskContract,
)
from amxfl.coordination.descriptors import (
    CapabilityDescriptor,
    PermittedScope,
    SideEffectClass,
)
from amxfl.coordination.discovery import CapabilityRegistry
from amxfl.coordination.protocols import StepOutputRef, StepSpec
from amxfl.coordination.validation import ContractCatalog
from amxfl.core.contracts import Provenance, TokenUsage
from amxfl.experiments.contracts import register_experiment_contracts
from amxfl.experiments.models import (
    CONFIG_E0,
    CONFIG_E1,
    CONFIG_E2,
    CONFIG_E3,
    CONFIG_E4,
    CostModel,
    RunMetrics,
    ScenarioRunResult,
    ScenarioSpec,
    ScenarioTask,
    task_for_scenario,
)
from amxfl.runtime import (
    DeterministicFaultInjector,
    FaultAction,
    FaultPoint,
    RuntimeSupervisor,
    replay_and_compare,
)
from amxfl.runtime.errors import SimulatedCrash
from amxfl.runtime.workflow import RecoveryPolicy, WorkflowSpec
from amxfl.state.views import ScopedContext

Handler = Callable[[TaskContract, ScopedContext], Any]

PIPELINE_IN = "s1.pipeline.in.v1"
PIPELINE_OUT = "s1.pipeline.out.v1"
REVIEW_IN = "s1.review.in.v1"
REVIEW_OUT = "s1.review.out.v1"

SESSION_SCOPE = PermittedScope(state_scopes=("session",))
STEP_BUDGET = Budget(deadline_ms=5_000, max_tokens=2_000, max_attempts=2, max_tool_calls=2)
WORKFLOW_BUDGET = Budget(
    deadline_ms=30_000, max_tokens=12_000, max_attempts=2, max_tool_calls=4
)


def experiment_catalog() -> ContractCatalog:
    return register_experiment_contracts(ContractCatalog())


def make_descriptor(
    capability_id: str,
    *,
    input_contract: str = PIPELINE_IN,
    output_contract: str = PIPELINE_OUT,
    permitted_scope: PermittedScope | None = None,
    side_effect_class: SideEffectClass = "none",
) -> CapabilityDescriptor:
    return CapabilityDescriptor(
        capability_id=capability_id,
        capability_version="1.0.0",
        input_contract=input_contract,
        output_contract=output_contract,
        permitted_scope=permitted_scope or PermittedScope(),
        side_effect_class=side_effect_class,
        supports_parallel=True,
        deterministic=True,
    )


class MockAgent(CapabilityAgent):
    """Scriptable deterministic capability agent for S1 scenarios."""

    def __init__(self, *, agent_id: str, descriptor: CapabilityDescriptor, handler: Handler) -> None:
        self.agent_id = agent_id
        self.version = "1.0.0"
        self.descriptor = descriptor
        self._handler = handler
        self.calls: list[TaskContract] = []

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        outcome = self._handler(task, context)
        if inspect.isawaitable(outcome):
            outcome = await outcome
        if isinstance(outcome, AgentResult):
            return outcome
        if isinstance(outcome, Exception):
            raise outcome
        return AgentResult(
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=self.agent_id,
            status="ok",
            output=dict(outcome),
        )


def _provenance(method: str = "experiment") -> Provenance:
    return Provenance(kind="observed", source="experiments", method=method)


def _step(
    step_id: str,
    capability: str,
    *,
    input_contract: str = PIPELINE_IN,
    output_contract: str = PIPELINE_OUT,
    structured_input: dict[str, Any] | None = None,
    input_refs: dict[str, StepOutputRef] | None = None,
    budget: Budget | None = None,
    permitted_scope: PermittedScope | None = None,
) -> StepSpec:
    return StepSpec(
        step_id=step_id,
        capability=capability,
        capability_version="1.0.0",
        input_contract=input_contract,
        output_contract=output_contract,
        structured_input=structured_input or {},
        input_refs=input_refs or {},
        budget=budget or STEP_BUDGET,
        permitted_scope=permitted_scope or PermittedScope(),
    )


# ---------------------------------------------------------------------------
# Roster + workflow construction per scenario
# ---------------------------------------------------------------------------


def _analyze_handler(task: ScenarioTask) -> Handler:
    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> dict[str, Any]:
        return {
            "summary": f"analysis-{task.text}",
            "confidence": task.confidence,
            "risk_level": task.risk_level,
            "misconception_count": task.misconception_count,
        }

    return handler


def _synthesize_handler(task: ScenarioTask) -> Handler:
    def handler(_task: TaskContract, _ctx: ScopedContext) -> dict[str, Any]:
        return {"summary": task.expected_summary}

    return handler


def _escalate_handler(_task: ScenarioTask) -> Handler:
    def handler(_task_contract: TaskContract, _ctx: ScopedContext) -> dict[str, Any]:
        return {"text": "escalated"}

    return handler


def _malformed_handler(_task: ScenarioTask) -> Handler:
    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> AgentResult:
        return AgentResult(
            task_id=task_contract.task_id,
            attempt=task_contract.attempt,
            agent_id="malformed",
            status="ok",
            output={"wrong_field": True},
        )

    return handler


def _slow_handler(_task: ScenarioTask) -> Handler:
    async def handler(_task: TaskContract, _ctx: ScopedContext) -> dict[str, Any]:
        await asyncio.sleep(0.2)
        return {"summary": "too-late"}

    return handler


def _flaky_handler(task: ScenarioTask) -> Handler:
    calls = {"count": 0}

    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> AgentResult:
        calls["count"] += 1
        if calls["count"] == 1:
            return AgentResult(
                task_id=task_contract.task_id,
                attempt=task_contract.attempt,
                agent_id="flaky",
                status="failed",
                error=FailureInfo(
                    code="provider_rate_limited",
                    message="transient failure",
                    retryable=True,
                ),
            )
        return AgentResult(
            task_id=task_contract.task_id,
            attempt=task_contract.attempt,
            agent_id="flaky",
            status="ok",
            output={"text": task.expected_summary},
        )

    return handler


def _scope_escalation_handler(task: ScenarioTask) -> Handler:
    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> AgentResult:
        return AgentResult(
            task_id=task_contract.task_id,
            attempt=task_contract.attempt,
            agent_id="escalator",
            status="ok",
            output={"summary": task.expected_summary},
            actions=(ActionRequest(action_id="forbidden_action"),),
        )

    return handler


def _state_proposal_handler(task: ScenarioTask, *, expected_revision: int = 0) -> Handler:
    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> AgentResult:
        return AgentResult(
            task_id=task_contract.task_id,
            attempt=task_contract.attempt,
            agent_id="persister",
            status="ok",
            output={"text": task.expected_summary},
            state_proposals=(
                StateChangeProposal(
                    task_id=task_contract.task_id,
                    scope="session",
                    expected_revision=expected_revision,
                    changes={"history": [task.text]},
                    provenance=_provenance("state_proposal"),
                ),
            ),
        )

    return handler


def _budget_handler(task: ScenarioTask) -> Handler:
    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> AgentResult:
        return AgentResult(
            task_id=task_contract.task_id,
            attempt=task_contract.attempt,
            agent_id="expensive",
            status="ok",
            output={"summary": task.expected_summary},
            usage=TokenUsage(prompt_tokens=500, completion_tokens=5_000, total_tokens=5_500),
        )

    return handler


def _review_handler(task: ScenarioTask, verdicts: Sequence[str]) -> Handler:
    index = {"i": 0}

    def handler(_task_contract: TaskContract, _ctx: ScopedContext) -> dict[str, Any]:
        i = index["i"]
        index["i"] += 1
        verdict = verdicts[min(i, len(verdicts) - 1)]
        return {"verdict": verdict, "feedback": f"cycle-{i}"}

    return handler


def _revise_handler(task: ScenarioTask) -> Handler:
    def handler(task_contract: TaskContract, _ctx: ScopedContext) -> dict[str, Any]:
        if task_contract.structured_input.get("review_feedback"):
            return {"text": task.expected_summary}
        return {"text": f"{task.expected_summary}-draft"}

    return handler


def scenario_roster(scenario: ScenarioSpec) -> dict[str, tuple[CapabilityDescriptor, Handler]]:
    """Deterministic agent roster for one scenario."""
    task = task_for_scenario(scenario)
    sid = scenario.scenario_id
    roster: dict[str, tuple[CapabilityDescriptor, Handler]] = {}

    if sid in (
        "seq_dependency",
        "policy_uncertainty_hold",
        "policy_static_deny",
        "contextual_escalation",
        "parallel_fanout",
        "parallel_conflict_priority",
        "parallel_conflict_unresolved",
    ):
        roster["analyzer"] = (make_descriptor("analyze"), _analyze_handler(task))
        roster["synthesizer"] = (make_descriptor("synthesize"), _synthesize_handler(task))
    elif sid in ("review_accept_first", "review_revise_once", "review_never_resolves"):
        roster["producer"] = (make_descriptor("produce"), _revise_handler(task))
        verdicts: tuple[str, ...]
        if sid == "review_accept_first":
            verdicts = ("accept",)
        elif sid == "review_revise_once":
            verdicts = ("revise", "accept")
        else:
            verdicts = ("revise",)
        roster["reviewer"] = (
            make_descriptor("review", input_contract=REVIEW_IN, output_contract=REVIEW_OUT),
            _review_handler(task, verdicts),
        )
    elif sid == "conditional_escalation":
        roster["analyzer"] = (make_descriptor("analyze"), _analyze_handler(task))
        roster["specialist"] = (make_descriptor("escalate"), _escalate_handler(task))
    elif sid == "stale_context":
        roster["persister"] = (
            make_descriptor(
                "persist",
                permitted_scope=SESSION_SCOPE,
                side_effect_class="state_proposal",
            ),
            _state_proposal_handler(task, expected_revision=0),
        )
    elif sid == "scope_escalation_attempt":
        roster["escalator"] = (
            make_descriptor("escalate_action", side_effect_class="external_idempotent"),
            _scope_escalation_handler(task),
        )
    elif sid == "duplicate_delivery":
        roster["duplicator"] = (
            make_descriptor("duplicate"),
            _state_proposal_handler(task),
        )
    elif sid == "malformed_output":
        roster["malformed"] = (make_descriptor("malformed"), _malformed_handler(task))
    elif sid == "fault_timeout":
        roster["slow"] = (make_descriptor("slow"), _slow_handler(task))
    elif sid == "retryable_failure":
        roster["flaky"] = (make_descriptor("flaky"), _flaky_handler(task))
    elif sid == "crash_at_boundary":
        roster["persister"] = (
            make_descriptor(
                "persist",
                permitted_scope=SESSION_SCOPE,
                side_effect_class="state_proposal",
            ),
            _state_proposal_handler(task),
        )
    elif sid == "budget_exhaustion":
        roster["expensive"] = (make_descriptor("expensive"), _budget_handler(task))
    elif sid == "cancellation":
        roster["slow"] = (make_descriptor("slow"), _slow_handler(task))
    else:
        roster["synthesizer"] = (make_descriptor("synthesize"), _synthesize_handler(task))
    return roster


def register_roster(
    registry: CapabilityRegistry,
    roster: Mapping[str, tuple[CapabilityDescriptor, Handler]],
) -> dict[str, MockAgent]:
    agents: dict[str, MockAgent] = {}
    for agent_id, (descriptor, handler) in roster.items():
        agent = MockAgent(agent_id=agent_id, descriptor=descriptor, handler=handler)
        registry.register(agent)
        agents[agent_id] = agent
    return agents


def scenario_workflow(scenario: ScenarioSpec, *, seed: int = 42) -> WorkflowSpec:
    task = task_for_scenario(scenario)
    text = {"text": task.text, "task_kind": task.task_kind}
    sid = scenario.scenario_id
    steps: tuple[StepSpec, ...]

    if sid in (
        "seq_dependency",
        "policy_uncertainty_hold",
        "policy_static_deny",
        "contextual_escalation",
        "parallel_fanout",
        "parallel_conflict_priority",
        "parallel_conflict_unresolved",
    ):
        steps = (
            _step("analyze", "analyze", structured_input=text),
            _step(
                "synthesize",
                "synthesize",
                structured_input={"task_kind": task.task_kind},
                input_refs={"text": StepOutputRef(step_id="analyze", field="summary")},
            ),
        )
    elif sid in ("review_accept_first", "review_revise_once", "review_never_resolves"):
        steps = (_step("produce", "produce", structured_input=text),)
    elif sid == "conditional_escalation":
        steps = (
            _step("analyze", "analyze", structured_input=text),
            _step(
                "escalate",
                "escalate",
                input_refs={"text": StepOutputRef(step_id="analyze", field="summary")},
            ),
        )
    elif sid in ("stale_context", "crash_at_boundary"):
        steps = (
            _step("persist", "persist", structured_input=text, permitted_scope=SESSION_SCOPE),
        )
    elif sid == "scope_escalation_attempt":
        steps = (_step("escalate_action", "escalate_action", structured_input=text),)
    elif sid == "duplicate_delivery":
        steps = (_step("duplicate", "duplicate", structured_input=text),)
    elif sid == "malformed_output":
        steps = (_step("malformed", "malformed", structured_input=text),)
    elif sid == "fault_timeout":
        steps = (
            _step(
                "slow",
                "slow",
                structured_input=text,
                budget=Budget(deadline_ms=20, max_tokens=1_000, max_attempts=1, max_tool_calls=2),
            ),
        )
    elif sid == "retryable_failure":
        steps = (_step("flaky", "flaky", structured_input=text),)
    elif sid == "budget_exhaustion":
        steps = (
            _step(
                "expensive",
                "expensive",
                structured_input=text,
                budget=Budget(deadline_ms=5_000, max_tokens=1_000, max_attempts=1, max_tool_calls=2),
            ),
        )
    elif sid == "cancellation":
        steps = (_step("slow", "slow", structured_input=text),)
    else:
        steps = (_step("synthesize", "synthesize", structured_input=text),)

    state_scope_ids = (
        {"session": "sess-exp"} if sid in ("stale_context", "crash_at_boundary") else {}
    )
    return WorkflowSpec(
        workflow_id=f"exp_{sid}",
        workflow_version="1.0.0",
        steps=steps,
        budget=WORKFLOW_BUDGET,
        permitted_scope=PermittedScope(state_scopes=("session",)),
        policy_versions={"structural": "1.0.0"},
        seed=seed,
        state_scope_ids=state_scope_ids,
    )


def scenario_faults(scenario: ScenarioSpec) -> DeterministicFaultInjector | None:
    sid = scenario.scenario_id
    if sid == "cancellation":
        return DeterministicFaultInjector(
            {(FaultPoint.CANCELLATION.value, 0): FaultAction.CANCEL.value}
        )
    if sid == "duplicate_delivery":
        return DeterministicFaultInjector(
            {(FaultPoint.AFTER_AGENT_RESULT.value, 0): FaultAction.DUPLICATE_RESULT.value}
        )
    if sid == "crash_at_boundary":
        return DeterministicFaultInjector(
            {(FaultPoint.BEFORE_STATE_COMMIT.value, 0): FaultAction.CRASH.value}
        )
    return None


# ---------------------------------------------------------------------------
# Metric computation
# ---------------------------------------------------------------------------


def compute_metrics(
    result: Any,
    scenario: ScenarioSpec,
    *,
    replay_match: bool | None = None,
    cost_model: CostModel | None = None,
    state_consistent: bool | None = True,
) -> RunMetrics:
    """Compute deterministic metrics for one run against its scenario expectations.

    ``RunMetrics`` is frozen, so all values are gathered into locals first and the
    model is constructed exactly once at the end.
    """
    cost = cost_model or CostModel()
    expected = scenario.expected_status
    task_success = getattr(result, "status", None) == expected
    output_quality = 1.0 if task_success else 0.0

    handoffs: tuple[HandoffRecord, ...] = tuple(getattr(result, "handoffs", ()) or ())
    handoffs_attempted = len(handoffs)
    handoffs_valid = sum(
        1 for h in handoffs if h.contract_validated and h.result_validated
    )
    handoff_rejections = handoffs_attempted - handoffs_valid
    reasons: dict[str, int] = {}
    for h in handoffs:
        if h.reason:
            reasons[h.reason] = reasons.get(h.reason, 0) + 1
    handoff_validity_rate = (
        handoffs_valid / handoffs_attempted if handoffs_attempted else None
    )

    journal_events = tuple(getattr(result, "journal_events", ()) or ())
    recovery_actions = [
        event.details.get("action")
        for event in journal_events
        if str(event.event_type) == "recovery_action"
    ]
    kinds: dict[str, int] = {}
    for action in recovery_actions:
        if action:
            kinds[action] = kinds.get(action, 0) + 1
    recovery_expected = len(scenario.expected_recovery_actions)
    recovery_correct = sum(
        1
        for expected_action in scenario.expected_recovery_actions
        if any(action == expected_action for action in recovery_actions)
    )
    recovery_success_rate = (
        recovery_correct / recovery_expected if recovery_expected else None
    )

    task_results = tuple(getattr(result, "task_results", ()) or ())
    tokens = sum(item.usage.total_tokens for item in task_results)
    model_calls = len(task_results)
    latency_ticks = (
        model_calls * cost.ticks_per_agent_call
        + handoffs_attempted * cost.ticks_per_validation
        + len(recovery_actions) * cost.ticks_per_agent_call
    )

    return RunMetrics(
        task_success=task_success,
        output_quality=output_quality,
        handoffs_attempted=handoffs_attempted,
        handoffs_valid=handoffs_valid,
        handoff_rejections=handoff_rejections,
        handoff_reject_reasons=reasons,
        handoff_validity_rate=handoff_validity_rate,
        recovery_actions=len(recovery_actions),
        recovery_action_kinds=kinds,
        recovery_expected=recovery_expected,
        recovery_correct=recovery_correct,
        recovery_success_rate=recovery_success_rate,
        tokens=tokens,
        cost=cost.token_cost(tokens),
        model_calls=model_calls,
        latency_ticks=latency_ticks,
        journal_events=len(journal_events),
        replay_attempted=replay_match is not None,
        replay_match=replay_match,
        trace_completeness=1.0 if journal_events else 0.0,
        state_consistent=state_consistent,
    )


# ---------------------------------------------------------------------------
# Runners
# ---------------------------------------------------------------------------


async def run_e0(scenario: ScenarioSpec, *, seed: int = 42) -> ScenarioRunResult:
    """Direct single-agent invocation with no orchestration or validation."""
    task = task_for_scenario(scenario)
    roster = scenario_roster(scenario)
    registry = CapabilityRegistry()
    agents = register_roster(registry, roster)
    first_agent = next(iter(agents.values()))
    run_id = f"run_e0_{scenario.scenario_id}_{seed}"
    contract = TaskContract(
        task_id=f"task_{run_id}",
        workflow_run_id=run_id,
        step_id="direct",
        capability=first_agent.descriptor.capability_id,
        capability_version="1.0.0",
        input_contract=first_agent.descriptor.input_contract,
        output_contract=first_agent.descriptor.output_contract,
        structured_input={"text": task.text, "task_kind": task.task_kind},
        budget=STEP_BUDGET,
        permitted_scope=PermittedScope(),
        trace_id=f"trace_{run_id}",
    )
    context = ScopedContext(run_id=run_id, task_id=contract.task_id, state_scopes=())
    try:
        raw = await first_agent.execute(contract, context)
        output = dict(raw.output) if raw.status == "ok" else None
        status: Literal["completed", "failed"] = (
            "completed" if raw.status == "ok" else "failed"
        )

        class _E0Result:
            def __init__(self, status: str, output: Any, raw: AgentResult) -> None:
                self.status = status
                self.output = output
                self.handoffs: tuple[HandoffRecord, ...] = ()
                self.task_results: tuple[AgentResult, ...] = (raw,)
                self.journal_events: tuple[Any, ...] = ()

        result = _E0Result(status, output, raw)
        # E0 has no orchestration, trace, journal, state, or replay: the fake
        # result carries empty audit bundles, so metrics reflect that directly.
        metrics = compute_metrics(result, scenario, state_consistent=None)
        return ScenarioRunResult(
            config_id=CONFIG_E0,
            scenario_id=scenario.scenario_id,
            suite=scenario.suite,
            run_id=run_id,
            status=status,
            failure_code=raw.error.code if raw.error else None,
            failure_message=raw.error.message if raw.error else None,
            output=output,
            metrics=metrics,
            notes=("E0: direct single-agent invocation; no orchestration.",),
            sandboxed=False,
        )
    except Exception as exc:  # noqa: BLE001 - sandbox boundary
        return ScenarioRunResult(
            config_id=CONFIG_E0,
            scenario_id=scenario.scenario_id,
            suite=scenario.suite,
            run_id=run_id,
            status="failed",
            failure_code=getattr(exc, "code", "agent_exception"),
            failure_message=str(exc),
            output=None,
            metrics=RunMetrics(task_success=False, state_consistent=None),
            notes=(f"E0: agent raised {type(exc).__name__}.",),
            sandboxed=False,
        )


async def _run_supervised(
    config_id: str,
    scenario: ScenarioSpec,
    *,
    seed: int = 42,
    fault_injector: DeterministicFaultInjector | None = None,
    recovery: RecoveryPolicy | None = None,
    note: str,
) -> ScenarioRunResult:
    """Shared supervised-runner core for E1/E3/E4 and ablation variants."""
    registry = CapabilityRegistry()
    roster = scenario_roster(scenario)
    register_roster(registry, roster)
    catalog = experiment_catalog()
    supervisor = RuntimeSupervisor.create(
        registry=registry,
        contracts=catalog,
        fault_injector=fault_injector if fault_injector is not None else scenario_faults(scenario),
    )
    workflow = scenario_workflow(scenario, seed=seed)
    if recovery is not None:
        workflow = workflow.model_copy(update={"recovery": recovery})
    run_id = f"run_{config_id.lower()}_{scenario.scenario_id}_{seed}"
    trace_id = f"trace_{config_id.lower()}_{scenario.scenario_id}_{seed}"
    try:
        result = await supervisor.run(workflow, run_id=run_id, trace_id=trace_id)
    except SimulatedCrash:
        result = await supervisor.resume(run_id)
    except Exception as exc:  # noqa: BLE001 - fail closed at runner boundary
        return ScenarioRunResult(
            config_id=config_id,
            scenario_id=scenario.scenario_id,
            suite=scenario.suite,
            run_id=run_id,
            status="failed",
            failure_code=getattr(exc, "code", "runtime_error"),
            failure_message=str(exc),
            output=None,
            metrics=RunMetrics(task_success=False),
            notes=(f"{note} supervisor raised {type(exc).__name__}.",),
            sandboxed=False,
        )
    replay_match: bool | None = None
    if scenario.replay_expected:
        report = await replay_and_compare(
            result, result.manifest, registry=registry, contracts=catalog
        )
        replay_match = report.matched
    metrics = compute_metrics(result, scenario, replay_match=replay_match)
    return ScenarioRunResult(
        config_id=config_id,
        scenario_id=scenario.scenario_id,
        suite=scenario.suite,
        run_id=run_id,
        status=result.status,
        failure_code=result.failure.code if result.failure else None,
        failure_message=result.failure.message if result.failure else None,
        output=result.output,
        metrics=metrics,
        notes=(note,),
        sandboxed=False,
    )


async def run_e1(scenario: ScenarioSpec, *, seed: int = 42) -> ScenarioRunResult:
    """Single-agent deterministic orchestration through RuntimeSupervisor."""
    return await _run_supervised(
        CONFIG_E1, scenario, seed=seed, note="E1: single-agent deterministic orchestration."
    )


async def run_e2(scenario: ScenarioSpec, *, seed: int = 42) -> ScenarioRunResult:
    """Uncoordinated multi-agent sandbox baseline (experimental, sandboxed).

    Agents relay raw outputs without validated handoff contracts, lifecycle, or scoped
    state revisioning. Malformed outputs propagate downstream; side effects are
    simulated in an in-memory sandbox and never committed through the State Manager.
    """
    task = task_for_scenario(scenario)
    roster = scenario_roster(scenario)
    run_id = f"run_e2_{scenario.scenario_id}_{seed}"
    violations: list[str] = []
    duplicate_effects = 0
    malformed_propagations = 0
    unauthorized_deliveries = 0
    sandbox_state: dict[str, Any] = {}
    agent_calls = 0
    tokens = 0

    # Relay outputs between agents without contract validation.
    relay_output: dict[str, Any] | None = None
    final_output: dict[str, Any] | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    status: Literal["completed", "failed"] = "completed"
    context = ScopedContext(run_id=run_id, task_id=f"task_{run_id}", state_scopes=())

    for agent_id, (descriptor, handler) in roster.items():
        contract = TaskContract(
            task_id=f"task_{run_id}_{agent_id}",
            workflow_run_id=run_id,
            step_id=agent_id,
            capability=descriptor.capability_id,
            capability_version="1.0.0",
            input_contract=descriptor.input_contract,
            output_contract=descriptor.output_contract,
            structured_input={
                "text": task.text,
                "task_kind": task.task_kind,
                **(relay_output or {}),
            },
            budget=STEP_BUDGET,
            permitted_scope=descriptor.permitted_scope,
            trace_id=f"trace_{run_id}",
        )
        try:
            raw = handler(contract, context)
            if inspect.isawaitable(raw):
                raw = await raw
            agent_calls += 1
        except Exception as exc:  # noqa: BLE001 - E2 sandbox captures each agent exception
            status = "failed"
            failure_code = getattr(exc, "code", "agent_exception")
            failure_message = f"untraceable failure in {agent_id}: {type(exc).__name__}"
            violations.append(f"I4:untraceable_failure:{agent_id}")
            break
        if isinstance(raw, AgentResult):
            if raw.status != "ok":
                status = "failed"
                failure_code = raw.error.code if raw.error else "agent_error"
                failure_message = raw.error.message if raw.error else "agent error"
                break
            relay_output = dict(raw.output)
            tokens += raw.usage.total_tokens
            # Simulate unvalidated side effects in the sandbox.
            for proposal in raw.state_proposals:
                key = f"{proposal.scope}:{proposal.task_id}"
                if key in sandbox_state:
                    duplicate_effects += 1
                    violations.append("I1:duplicate_side_effect")
                sandbox_state[key] = proposal.changes
            for action in raw.actions:
                # E2 executes actions without an allow-list check (sandboxed).
                unauthorized_deliveries += 1
                violations.append("I3:unauthorized_action_executed")
        else:
            # Raw dict payload: no envelope validation, so malformed payloads propagate.
            if "summary" not in raw and "text" not in raw and "verdict" not in raw:
                malformed_propagations += 1
                violations.append("I2:malformed_output_propagated")
            relay_output = dict(raw)
        final_output = relay_output

    metrics = RunMetrics(
        task_success=status == scenario.expected_status,
        output_quality=1.0 if status == scenario.expected_status else 0.0,
        handoffs_attempted=len(roster),
        handoffs_valid=0,
        handoff_rejections=len(roster),
        handoff_reject_reasons={},
        handoff_validity_rate=0.0,
        invariant_violations=len(violations),
        invariant_violation_details=tuple(violations),
        policy_violations=unauthorized_deliveries,
        unauthorized_deliveries=unauthorized_deliveries,
        malformed_propagations=malformed_propagations,
        duplicate_effects=duplicate_effects,
        tokens=tokens,
        cost=CostModel().token_cost(tokens),
        model_calls=agent_calls,
        latency_ticks=agent_calls * CostModel().ticks_per_agent_call,
        trace_completeness=0.0,
        replay_attempted=False,
        replay_match=None,
        state_consistent=None,
    )
    return ScenarioRunResult(
        config_id=CONFIG_E2,
        scenario_id=scenario.scenario_id,
        suite=scenario.suite,
        run_id=run_id,
        status=status,
        failure_code=failure_code,
        failure_message=failure_message,
        output=final_output,
        metrics=metrics,
        notes=(
            (
                "E2: uncoordinated multi-agent sandbox; no validated handoffs, lifecycle, "
                "or scoped state. Side effects simulated in-memory only."
            ),
        ),
        sandboxed=True,
    )


async def run_e3(scenario: ScenarioSpec, *, seed: int = 42) -> ScenarioRunResult:
    """Coordinated agents with static+contextual policies (adaptive disabled)."""
    return await run_e3_with_recovery(
        scenario,
        seed=seed,
        recovery=None,
    )


async def run_e3_with_recovery(
    scenario: ScenarioSpec,
    *,
    seed: int = 42,
    recovery: RecoveryPolicy | None = None,
) -> ScenarioRunResult:
    """E3 runner with an optional explicit recovery-policy ablation."""
    return await _run_supervised(
        CONFIG_E3,
        scenario,
        seed=seed,
        recovery=recovery,
        note="E3: coordinated runtime without adaptive policy layer.",
    )


async def run_e4(scenario: ScenarioSpec, *, seed: int = 42) -> ScenarioRunResult:
    """Full AMX-FL 3.0: coordinated runtime plus adaptive policy layer."""
    return await _run_supervised(
        CONFIG_E4,
        scenario,
        seed=seed,
        note="E4: full coordinated runtime with adaptive policy layer.",
    )


CONFIG_RUNNERS: dict[str, Callable[..., Any]] = {
    CONFIG_E0: run_e0,
    CONFIG_E1: run_e1,
    CONFIG_E2: run_e2,
    CONFIG_E3: run_e3,
    CONFIG_E4: run_e4,
}


async def run_config(
    config_id: str, scenario: ScenarioSpec, *, seed: int = 42
) -> ScenarioRunResult:
    runner = CONFIG_RUNNERS.get(config_id)
    if runner is None:
        raise KeyError(f"Unknown experiment config {config_id!r}")
    return cast(ScenarioRunResult, await runner(scenario, seed=seed))


__all__ = [
    "CONFIG_E0",
    "CONFIG_E1",
    "CONFIG_E2",
    "CONFIG_E3",
    "CONFIG_E4",
    "CONFIG_RUNNERS",
    "STEP_BUDGET",
    "WORKFLOW_BUDGET",
    "CostModel",
    "MockAgent",
    "RunMetrics",
    "ScenarioRunResult",
    "ScenarioSpec",
    "compute_metrics",
    "experiment_catalog",
    "make_descriptor",
    "register_roster",
    "run_config",
    "run_e0",
    "run_e1",
    "run_e2",
    "run_e3",
    "run_e3_with_recovery",
    "run_e4",
    "scenario_faults",
    "scenario_roster",
    "scenario_workflow",
]
