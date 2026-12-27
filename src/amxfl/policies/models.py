"""Policy and situation-assessment contracts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import EvidenceItem, StrictModel, new_id
from amxfl.core.state import GroupState, LearnerState, SessionState
from amxfl.policies.interventions import InterventionDefinition


class SituationAssessment(StrictModel):
    """Structured output expected from a moderation/assessment agent."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    intervention_required: bool
    situation: str = Field(min_length=1)
    recommended_intervention_id: str | None = None
    policy_reference: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reasoning_summary: str = Field(min_length=1)
    target_learner_id: str | None = None
    misconception_target: str | None = None


class PolicyContext(StrictModel):
    """Immutable input to deterministic policy rules."""

    trace_id: str
    session: SessionState
    learners: dict[str, LearnerState] = Field(default_factory=dict)
    group: GroupState | None = None
    assessment: SituationAssessment
    intervention: InterventionDefinition | None = None
    evidence: tuple[EvidenceItem, ...] = ()
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)


class RuleOutcome(StrictModel):
    rule_id: str
    rule_version: str
    passed: bool
    code: str | None = None
    message: str = ""
    blocking: bool = True


class PolicyDecision(StrictModel):
    decision_id: str = Field(default_factory=lambda: new_id("pol"))
    trace_id: str
    decision: Literal["allow", "deny", "no_intervention"]
    policy_version: str
    intervention_id: str | None = None
    intervention_version: str | None = None
    selected_rule_ids: tuple[str, ...] = ()
    outcomes: tuple[RuleOutcome, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
