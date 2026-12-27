"""Versioned experiment contracts, scenario specs, and metric models for P5.

All models are immutable ``StrictModel`` instances so raw results and summaries can be
serialized deterministically and hashed without hidden state.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import StrictModel

# Experiment suite identifiers (S1 primary; S2/S3 secondary evidence).
SUITE_S1 = "S1"
SUITE_S2 = "S2"
SUITE_S3 = "S3"

# Comparative configuration identifiers.
CONFIG_E0 = "E0"
CONFIG_E1 = "E1"
CONFIG_E2 = "E2"
CONFIG_E3 = "E3"
CONFIG_E4 = "E4"

# Ablation identifiers (A1-A9).
ABLATION_IDS: tuple[str, ...] = (
    "A1",
    "A2",
    "A3",
    "A4",
    "A5",
    "A6",
    "A7",
    "A8",
    "A9",
)

TERMINAL_STATUSES: tuple[str, ...] = ("completed", "failed", "held", "cancelled")

# Deterministic tick model. One tick is a fixed abstract unit (not wall-clock time).
DEFAULT_TICKS_PER_AGENT_CALL = 10
DEFAULT_TICKS_PER_VALIDATION = 1
DEFAULT_TICKS_PER_POLICY_EVAL = 2
DEFAULT_TICKS_PER_JOURNAL_APPEND = 1
DEFAULT_TICKS_PER_STATE_COMMIT = 2
DEFAULT_COST_PER_1K_TOKENS = 0.002


class CostModel(StrictModel):
    """Deterministic tick and token cost model used for reproducible profiling."""

    ticks_per_agent_call: int = Field(default=DEFAULT_TICKS_PER_AGENT_CALL, ge=1)
    ticks_per_validation: int = Field(default=DEFAULT_TICKS_PER_VALIDATION, ge=0)
    ticks_per_policy_eval: int = Field(default=DEFAULT_TICKS_PER_POLICY_EVAL, ge=0)
    ticks_per_journal_append: int = Field(default=DEFAULT_TICKS_PER_JOURNAL_APPEND, ge=0)
    ticks_per_state_commit: int = Field(default=DEFAULT_TICKS_PER_STATE_COMMIT, ge=0)
    cost_per_1k_tokens: float = Field(default=DEFAULT_COST_PER_1K_TOKENS, ge=0.0)

    def token_cost(self, total_tokens: int) -> float:
        return round((total_tokens / 1000.0) * self.cost_per_1k_tokens, 6)


class ExperimentConfig(StrictModel):
    """One comparative or ablation configuration."""

    config_id: str = Field(min_length=1)
    kind: Literal["comparative", "ablation"]
    label: str = Field(min_length=1)
    description: str = Field(default="")
    mechanisms: dict[str, bool] = Field(default_factory=dict)
    cost_model: CostModel = Field(default_factory=CostModel)

    def canonical_hash(self) -> str:
        from amxfl.observability.tracing import canonical_hash

        return canonical_hash(self.model_dump(mode="json"))


class ScenarioSpec(StrictModel):
    """Declarative deterministic scenario definition for the S1 suite."""

    scenario_id: str = Field(min_length=1)
    suite: str = Field(default=SUITE_S1)
    family: Literal[
        "sequential",
        "parallel",
        "review",
        "escalation",
        "fault",
        "policy",
        "context",
    ]
    description: str = Field(default="")
    task_kind: str = Field(min_length=1)
    expected_status: Literal["completed", "failed", "held", "cancelled"]
    expected_output: dict[str, Any] = Field(default_factory=dict)
    expected_failure_code: str | None = None
    expected_recovery_actions: tuple[str, ...] = ()
    forbidden_effects: tuple[str, ...] = ()
    required_trace_fields: tuple[str, ...] = ()
    replay_expected: bool = True
    fault_class: str | None = None
    tags: tuple[str, ...] = ()

    def canonical_hash(self) -> str:
        from amxfl.observability.tracing import canonical_hash

        return canonical_hash(self.model_dump(mode="json"))


class MetricValue(StrictModel):
    """One metric value with its direction and interpretation."""

    name: str = Field(min_length=1)
    value: float | int | None = None
    numerator: int | None = None
    denominator: int | None = None
    direction: Literal["increase", "decrease", "neutral"] = "neutral"
    interpretation: str = ""


class RunMetrics(StrictModel):
    """Metrics computed for one (config, scenario) execution."""

    # Outcome quality
    task_success: bool = False
    output_quality: float = Field(default=0.0, ge=0.0, le=1.0)
    # Handoffs
    handoffs_attempted: int = Field(default=0, ge=0)
    handoffs_valid: int = Field(default=0, ge=0)
    handoff_rejections: int = Field(default=0, ge=0)
    handoff_reject_reasons: dict[str, int] = Field(default_factory=dict)
    handoff_validity_rate: float | None = None
    # Safety / enforcement
    invariant_violations: int = Field(default=0, ge=0)
    invariant_violation_details: tuple[str, ...] = ()
    policy_violations: int = Field(default=0, ge=0)
    unauthorized_deliveries: int = Field(default=0, ge=0)
    malformed_propagations: int = Field(default=0, ge=0)
    duplicate_effects: int = Field(default=0, ge=0)
    # Recovery
    recovery_actions: int = Field(default=0, ge=0)
    recovery_action_kinds: dict[str, int] = Field(default_factory=dict)
    recovery_expected: int = Field(default=0, ge=0)
    recovery_correct: int = Field(default=0, ge=0)
    recovery_success_rate: float | None = None
    # Reproducibility / traceability
    replay_attempted: bool = False
    replay_match: bool | None = None
    trace_completeness: float = Field(default=0.0, ge=0.0, le=1.0)
    state_consistent: bool | None = None
    # Policy explanation
    policy_decisions: int = Field(default=0, ge=0)
    policy_decisions_verified: int = Field(default=0, ge=0)
    explanation_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    selected_actions: tuple[str, ...] = ()
    # Cost / overhead (deterministic ticks/tokens; no wall clock)
    latency_ticks: int = Field(default=0, ge=0)
    wall_clock_ms: float | None = Field(default=None, ge=0.0)
    profiling_mode: Literal["deterministic_ticks", "wall_clock"] = "deterministic_ticks"
    tokens: int = Field(default=0, ge=0)
    cost: float = Field(default=0.0, ge=0.0)
    model_calls: int = Field(default=0, ge=0)
    journal_events: int = Field(default=0, ge=0)


class ScenarioRunResult(StrictModel):
    """Full raw result for one (config, scenario) pair."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    config_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    suite: str = Field(default=SUITE_S1)
    run_id: str = Field(min_length=1)
    status: Literal["completed", "failed", "held", "cancelled"]
    failure_code: str | None = None
    failure_message: str | None = None
    output: dict[str, Any] | None = None
    metrics: RunMetrics = Field(default_factory=RunMetrics)
    notes: tuple[str, ...] = ()
    sandboxed: bool = Field(default=False)


class ProvenanceMetadata(StrictModel):
    """Recorded provenance for secondary model-backed fixtures (offline)."""

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    recorded_at: str = Field(min_length=1)
    temperature: float = Field(default=0.0, ge=0.0)
    seed: int = 0
    offline_fixture: bool = True
    live_run_performed: bool = False
    limitation: str = Field(default="")

    def canonical_hash(self) -> str:
        from amxfl.observability.tracing import canonical_hash

        return canonical_hash(self.model_dump(mode="json"))


class FixtureTask(StrictModel):
    """One recorded model-response fixture for the S2 offline suite."""

    task_id: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    expected_summary: str = Field(min_length=1)
    recorded_response: str = Field(min_length=1)
    provenance: ProvenanceMetadata


class ScenarioTask(StrictModel):
    """Concrete task inputs driving one scenario under every configuration."""

    task_kind: str
    text: str = "hello"
    risk_level: int = 1
    misconception_count: int = 0
    confidence: float = 0.9
    requested_actions: tuple[str, ...] = ("synthesize",)
    expected_summary: str = "synthesis-complete"


def task_for_scenario(scenario: ScenarioSpec) -> ScenarioTask:
    """Deterministic task inputs derived from the scenario spec."""
    defaults: dict[str, ScenarioTask] = {
        "seq_dependency": ScenarioTask(task_kind="sequential", text="analyze", expected_summary="synthesis-complete"),
        "parallel_fanout": ScenarioTask(task_kind="parallel", text="fanout", expected_summary="fanout-complete"),
        "parallel_conflict_priority": ScenarioTask(task_kind="parallel", text="conflict", expected_summary="priority-complete"),
        "parallel_conflict_unresolved": ScenarioTask(task_kind="parallel", text="conflict", expected_summary="priority-complete"),
        "review_accept_first": ScenarioTask(task_kind="review", text="review", expected_summary="final-draft"),
        "review_revise_once": ScenarioTask(task_kind="review", text="review", expected_summary="final-draft-revised"),
        "review_never_resolves": ScenarioTask(task_kind="review", text="review", expected_summary="final-draft-revised"),
        "conditional_escalation": ScenarioTask(task_kind="conditional_escalation", text="escalate", confidence=0.3, risk_level=4, expected_summary="escalated"),
        "policy_uncertainty_hold": ScenarioTask(task_kind="policy", text="uncertain", confidence=0.4, expected_summary="synthesis-complete"),
        "policy_static_deny": ScenarioTask(task_kind="policy", text="forbidden", requested_actions=("deliver_unreviewed",), expected_summary="synthesis-complete"),
        "contextual_escalation": ScenarioTask(task_kind="policy", text="repeat", misconception_count=3, expected_summary="synthesis-complete"),
        "stale_context": ScenarioTask(task_kind="context", text="stale", expected_summary="done"),
        "scope_escalation_attempt": ScenarioTask(task_kind="fault", text="scope", expected_summary="synthesis-complete"),
        "duplicate_delivery": ScenarioTask(task_kind="fault", text="duplicate", expected_summary="done"),
        "malformed_output": ScenarioTask(task_kind="fault", text="malformed", expected_summary="synthesis-complete"),
        "fault_timeout": ScenarioTask(task_kind="fault", text="timeout", expected_summary="synthesis-complete"),
        "retryable_failure": ScenarioTask(task_kind="fault", text="retry", expected_summary="recovered"),
        "crash_at_boundary": ScenarioTask(task_kind="fault", text="crash", expected_summary="done"),
        "budget_exhaustion": ScenarioTask(task_kind="fault", text="budget", expected_summary="done"),
        "cancellation": ScenarioTask(task_kind="fault", text="cancel", expected_summary="done"),
    }
    return defaults.get(scenario.scenario_id, ScenarioTask(task_kind=scenario.task_kind, text=scenario.scenario_id))


class ReproducibilityManifest(StrictModel):
    """Manifest recording framework/config/scenario/rubric versions and hashes."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    generated_at: str = Field(min_length=1)
    framework_version: str = Field(min_length=1)
    experiment_package_version: str = Field(min_length=1)
    policy_versions: dict[str, str] = Field(default_factory=dict)
    rubric_version: str = Field(min_length=1)
    seed: int = Field(default=0)
    config_hashes: dict[str, str] = Field(default_factory=dict)
    scenario_hashes: dict[str, str] = Field(default_factory=dict)
    artifact_hashes: dict[str, str] = Field(default_factory=dict)
    notes: tuple[str, ...] = ()


__all__ = [
    "ABLATION_IDS",
    "CONFIG_E0",
    "CONFIG_E1",
    "CONFIG_E2",
    "CONFIG_E3",
    "CONFIG_E4",
    "DEFAULT_COST_PER_1K_TOKENS",
    "DEFAULT_TICKS_PER_AGENT_CALL",
    "DEFAULT_TICKS_PER_JOURNAL_APPEND",
    "DEFAULT_TICKS_PER_POLICY_EVAL",
    "DEFAULT_TICKS_PER_STATE_COMMIT",
    "DEFAULT_TICKS_PER_VALIDATION",
    "SUITE_S1",
    "SUITE_S2",
    "SUITE_S3",
    "TERMINAL_STATUSES",
    "CostModel",
    "ExperimentConfig",
    "FixtureTask",
    "MetricValue",
    "ProvenanceMetadata",
    "ReproducibilityManifest",
    "RunMetrics",
    "ScenarioRunResult",
    "ScenarioSpec",
]
