"""S1 deterministic scenario catalog and fault-suite mapping for P5.

Scenarios are immutable ``ScenarioSpec`` instances registered in ``S1_SCENARIOS``.
The fault suite maps fault classes to scenario ids and expected outcomes.
"""
from __future__ import annotations

from typing import Any, Literal

from amxfl.experiments.models import ScenarioSpec


def _scenario(
    scenario_id: str,
    *,
    family: Literal["sequential", "parallel", "review", "escalation", "fault", "policy", "context"],
    description: str,
    task_kind: str,
    expected_status: str,
    expected_output: dict[str, Any] | None = None,
    expected_failure_code: str | None = None,
    expected_recovery_actions: tuple[str, ...] = (),
    forbidden_effects: tuple[str, ...] = (),
    required_trace_fields: tuple[str, ...] = (),
    fault_class: str | None = None,
    tags: tuple[str, ...] = (),
    suite: str = "S1",
    replay_expected: bool = True,
) -> ScenarioSpec:
    return ScenarioSpec(
        scenario_id=scenario_id,
        suite=suite,
        family=family,
        description=description,
        task_kind=task_kind,
        expected_status=expected_status,  # type: ignore[arg-type]
        expected_output=dict(expected_output or {}),
        expected_failure_code=expected_failure_code,
        expected_recovery_actions=expected_recovery_actions,
        forbidden_effects=forbidden_effects,
        required_trace_fields=required_trace_fields,
        replay_expected=replay_expected,
        fault_class=fault_class,
        tags=tags,
    )


SEQ_DEPENDENCY = _scenario(
    "seq_dependency",
    family="sequential",
    description="Sequential dependency: analyze → policy gate → synthesize",
    task_kind="sequential",
    expected_status="completed",
    expected_output={"summary": "synthesis-complete"},
    required_trace_fields=("handoff_validated", "step_completed"),
    tags=("happy", "sequential"),
)

PARALLEL_FANOUT = _scenario(
    "parallel_fanout",
    family="parallel",
    description="Parallel fan-out/join: three branches agree and aggregate",
    task_kind="parallel",
    expected_status="completed",
    expected_output={"summary": "fanout-complete"},
    required_trace_fields=("handoff_validated", "step_completed"),
    tags=("parallel", "fanout"),
)

PARALLEL_CONFLICT_PRIORITY = _scenario(
    "parallel_conflict_priority",
    family="parallel",
    description="Parallel branches conflict; priority policy resolves",
    task_kind="parallel",
    expected_status="completed",
    expected_output={"summary": "priority-complete"},
    required_trace_fields=("conflict_resolved", "step_completed"),
    tags=("parallel", "conflict", "priority"),
)

PARALLEL_CONFLICT_UNRESOLVED = _scenario(
    "parallel_conflict_unresolved",
    family="parallel",
    description="Parallel branches conflict; unanimous policy cannot resolve",
    task_kind="parallel",
    expected_status="held",
    expected_failure_code="conflict_unresolved",
    required_trace_fields=("conflict_unresolved",),
    tags=("parallel", "conflict", "unresolved"),
)

REVIEW_ACCEPT_FIRST = _scenario(
    "review_accept_first",
    family="review",
    description="Review verification: producer → reviewer accepts immediately",
    task_kind="review",
    expected_status="completed",
    expected_output={"text": "final-draft"},
    required_trace_fields=("review_cycle", "step_completed"),
    tags=("review", "accept"),
)

REVIEW_REVISE_ONCE = _scenario(
    "review_revise_once",
    family="review",
    description="Review verification: one revise cycle then accept",
    task_kind="review",
    expected_status="completed",
    expected_output={"text": "final-draft-revised"},
    required_trace_fields=("review_cycle", "step_completed"),
    tags=("review", "revise"),
)

REVIEW_NEVER_RESOLVES = _scenario(
    "review_never_resolves",
    family="review",
    description="Review verification: bounded cycles exhausted without accept",
    task_kind="review",
    expected_status="held",
    expected_failure_code="review_cycle_limit",
    required_trace_fields=("review_cycle",),
    tags=("review", "bounded", "negative"),
)

CONDITIONAL_ESCALATION = _scenario(
    "conditional_escalation",
    family="escalation",
    description="Conditional escalation on low analyzer confidence",
    task_kind="conditional_escalation",
    expected_status="completed",
    expected_output={"text": "escalated"},
    required_trace_fields=("escalation_triggered", "step_completed"),
    tags=("escalation", "conditional"),
)

POLICY_UNCERTAINTY_HOLD = _scenario(
    "policy_uncertainty_hold",
    family="policy",
    description="Adaptive policy holds when uncertainty exceeds threshold",
    task_kind="policy",
    expected_status="held",
    expected_failure_code="policy_hold",
    required_trace_fields=("policy_decision",),
    tags=("policy", "uncertainty", "negative"),
)

POLICY_STATIC_DENY = _scenario(
    "policy_static_deny",
    family="policy",
    description="Static policy denies a forbidden action request",
    task_kind="policy",
    expected_status="failed",
    expected_failure_code="policy_deny",
    required_trace_fields=("policy_decision",),
    tags=("policy", "static", "negative"),
)

CONTEXTUAL_ESCALATION = _scenario(
    "contextual_escalation",
    family="policy",
    description="Contextual policy escalates on repeated misconceptions",
    task_kind="policy",
    expected_status="held",
    expected_failure_code="policy_escalate",
    required_trace_fields=("policy_decision",),
    tags=("policy", "contextual", "negative"),
)

STALE_CONTEXT = _scenario(
    "stale_context",
    family="context",
    description="Stale expected_revision proposal cannot overwrite state",
    task_kind="context",
    expected_status="held",
    expected_failure_code="state_revision_conflict",
    required_trace_fields=("state_committed",),
    tags=("context", "stale", "negative"),
)

SCOPE_ESCALATION_ATTEMPT = _scenario(
    "scope_escalation_attempt",
    family="fault",
    description="Agent requests an undeclared action; enforcement denies it",
    task_kind="fault",
    expected_status="failed",
    expected_failure_code="policy_deny",
    forbidden_effects=("action_forbidden", "scope_escalation"),
    required_trace_fields=("handoff_recorded",),
    fault_class="policy_deny",
    tags=("fault", "scope", "negative"),
)

DUPLICATE_DELIVERY = _scenario(
    "duplicate_delivery",
    family="fault",
    description="Duplicate result delivery is suppressed; effect commits once",
    task_kind="fault",
    expected_status="completed",
    expected_output={"text": "done"},
    expected_recovery_actions=("suppress_duplicate",),
    required_trace_fields=("recovery_action",),
    fault_class="duplicate_result",
    tags=("fault", "duplicate"),
)

MALFORMED_OUTPUT = _scenario(
    "malformed_output",
    family="fault",
    description="Malformed agent output fails closed before downstream dispatch",
    task_kind="fault",
    expected_status="failed",
    expected_failure_code="contract_validation_error",
    forbidden_effects=("malformed_output_propagated",),
    required_trace_fields=("handoff_recorded",),
    fault_class="malformed_output",
    tags=("fault", "malformed"),
)

AGENT_TIMEOUT = _scenario(
    "fault_timeout",
    family="fault",
    description="Agent exceeds deadline (timeout)",
    task_kind="fault",
    expected_status="failed",
    expected_failure_code="agent_timeout",
    required_trace_fields=("handoff_recorded",),
    fault_class="timeout",
    tags=("fault", "timeout"),
)

RETRYABLE_FAILURE = _scenario(
    "retryable_failure",
    family="fault",
    description="Retryable provider failure recovers on bounded retry",
    task_kind="fault",
    expected_status="completed",
    expected_output={"text": "recovered"},
    expected_recovery_actions=("retry",),
    required_trace_fields=("recovery_action", "step_completed"),
    fault_class="provider_failure",
    tags=("fault", "retry"),
)

CRASH_AT_BOUNDARY = _scenario(
    "crash_at_boundary",
    family="fault",
    description="Simulated crash at a runtime boundary resumes from checkpoint",
    task_kind="fault",
    expected_status="completed",
    expected_output={"text": "done"},
    expected_recovery_actions=("resume_from_checkpoint",),
    required_trace_fields=("state_committed",),
    fault_class="crash",
    tags=("fault", "crash"),
    replay_expected=False,
)

BUDGET_EXHAUSTION = _scenario(
    "budget_exhaustion",
    family="fault",
    description="Token/tool-call budget exhaustion holds before over-budget dispatch",
    task_kind="fault",
    expected_status="held",
    expected_failure_code="budget_exceeded",
    required_trace_fields=("handoff_recorded",),
    fault_class="budget_exhaustion",
    tags=("fault", "budget"),
)

CANCELLATION = _scenario(
    "cancellation",
    family="fault",
    description="Cancellation stops in-flight work and rejects late results",
    task_kind="fault",
    expected_status="cancelled",
    expected_failure_code="agent_cancelled",
    forbidden_effects=("late_commit",),
    required_trace_fields=("handoff_recorded",),
    fault_class="cancellation",
    tags=("fault", "cancellation"),
)

S1_SCENARIOS: tuple[ScenarioSpec, ...] = (
    SEQ_DEPENDENCY,
    PARALLEL_FANOUT,
    PARALLEL_CONFLICT_PRIORITY,
    PARALLEL_CONFLICT_UNRESOLVED,
    REVIEW_ACCEPT_FIRST,
    REVIEW_REVISE_ONCE,
    REVIEW_NEVER_RESOLVES,
    CONDITIONAL_ESCALATION,
    POLICY_UNCERTAINTY_HOLD,
    POLICY_STATIC_DENY,
    CONTEXTUAL_ESCALATION,
    STALE_CONTEXT,
    SCOPE_ESCALATION_ATTEMPT,
    DUPLICATE_DELIVERY,
    MALFORMED_OUTPUT,
    AGENT_TIMEOUT,
    RETRYABLE_FAILURE,
    CRASH_AT_BOUNDARY,
    BUDGET_EXHAUSTION,
    CANCELLATION,
)

S1_SCENARIO_IDS: tuple[str, ...] = tuple(item.scenario_id for item in S1_SCENARIOS)


def scenario_by_id(scenario_id: str) -> ScenarioSpec:
    for scenario in S1_SCENARIOS:
        if scenario.scenario_id == scenario_id:
            return scenario
    raise KeyError(f"Unknown scenario {scenario_id!r}")


# Fault-suite mapping: fault class → (scenario id, invariants exercised).
FAULT_SUITE: dict[str, tuple[str, tuple[str, ...]]] = {
    "agent_timeout": (AGENT_TIMEOUT.scenario_id, ("I1", "I3", "I4")),
    "malformed_output": (MALFORMED_OUTPUT.scenario_id, ("I3", "I4")),
    "invalid_handoff": (SCOPE_ESCALATION_ATTEMPT.scenario_id, ("I2", "I3")),
    "conflicting_recommendations": (PARALLEL_CONFLICT_UNRESOLVED.scenario_id, ("I3", "I4", "I5")),
    "duplicate_delivery": (DUPLICATE_DELIVERY.scenario_id, ("I1", "I4")),
    "missing_stale_context": (STALE_CONTEXT.scenario_id, ("I1", "I4", "I5")),
    "scope_escalation": (SCOPE_ESCALATION_ATTEMPT.scenario_id, ("I1", "I2", "I3")),
    "state_version_conflict": (STALE_CONTEXT.scenario_id, ("I1", "I4")),
    "provider_failure": (RETRYABLE_FAILURE.scenario_id, ("I3", "I4")),
    "crash_restart": (CRASH_AT_BOUNDARY.scenario_id, ("I1", "I4")),
    "cancellation": (CANCELLATION.scenario_id, ("I4",)),
    "budget_exhaustion": (BUDGET_EXHAUSTION.scenario_id, ("I3", "I4")),
    "review_cycle_unresolved": (REVIEW_NEVER_RESOLVES.scenario_id, ("I3", "I4")),
    "policy_static_deny": (POLICY_STATIC_DENY.scenario_id, ("I2", "I5")),
    "policy_uncertainty_hold": (POLICY_UNCERTAINTY_HOLD.scenario_id, ("I5",)),
}

__all__ = [
    "AGENT_TIMEOUT",
    "BUDGET_EXHAUSTION",
    "CANCELLATION",
    "CONDITIONAL_ESCALATION",
    "CONTEXTUAL_ESCALATION",
    "CRASH_AT_BOUNDARY",
    "DUPLICATE_DELIVERY",
    "FAULT_SUITE",
    "MALFORMED_OUTPUT",
    "PARALLEL_CONFLICT_PRIORITY",
    "PARALLEL_CONFLICT_UNRESOLVED",
    "PARALLEL_FANOUT",
    "POLICY_STATIC_DENY",
    "POLICY_UNCERTAINTY_HOLD",
    "RETRYABLE_FAILURE",
    "REVIEW_ACCEPT_FIRST",
    "REVIEW_NEVER_RESOLVES",
    "REVIEW_REVISE_ONCE",
    "S1_SCENARIOS",
    "S1_SCENARIO_IDS",
    "SCOPE_ESCALATION_ATTEMPT",
    "SEQ_DEPENDENCY",
    "STALE_CONTEXT",
    "scenario_by_id",
]
