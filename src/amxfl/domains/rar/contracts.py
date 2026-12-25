"""Versioned v3 input/output contracts for the RAR domain extension.

These models are registered in a ``ContractCatalog`` and validated by the shared
handoff validator before dispatch and after every agent return. They intentionally live
in the RAR extension package so no core v3 module imports domain types.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from amxfl.agents.equity import EquityReport
from amxfl.agents.evaluator import PedagogicalEvaluation
from amxfl.context.knowledge import KnowledgeRetrieval
from amxfl.core.contracts import StrictModel
from amxfl.policies.layered import PolicyDecisionRecord, UncertaintyInfo
from amxfl.policies.models import SituationAssessment
from amxfl.validation.models import ResponseValidationReport

# Contract identifiers (input, output) per RAR capability.
RAR_KNOWLEDGE_IN = "rar.knowledge.in.v1"
RAR_KNOWLEDGE_OUT = "rar.knowledge.out.v1"
RAR_ASSESSMENT_IN = "rar.assessment.in.v1"
RAR_ASSESSMENT_OUT = "rar.assessment.out.v1"
RAR_POLICY_IN = "rar.policy.in.v1"
RAR_POLICY_OUT = "rar.policy.out.v1"
RAR_TUTOR_IN = "rar.tutor.in.v1"
RAR_TUTOR_OUT = "rar.tutor.out.v1"
RAR_VALIDATION_IN = "rar.validation.in.v1"
RAR_VALIDATION_OUT = "rar.validation.out.v1"
RAR_EVALUATION_IN = "rar.evaluation.in.v1"
RAR_EVALUATION_OUT = "rar.evaluation.out.v1"
RAR_EQUITY_IN = "rar.equity.in.v1"
RAR_EQUITY_OUT = "rar.equity.out.v1"
RAR_OUTCOME_IN = "rar.outcome.in.v1"
RAR_OUTCOME_OUT = "rar.outcome.out.v1"

RAR_CAPABILITY_VERSION = "1.0.0"

# Capability identifiers bound to each input/output contract pair.
RAR_KNOWLEDGE_CAPABILITY = "rar.knowledge_retrieval"
RAR_ASSESSMENT_CAPABILITY = "rar.moderator_assessment"
RAR_POLICY_CAPABILITY = "rar.policy_gate"
RAR_TUTOR_CAPABILITY = "rar.tutor_draft"
RAR_VALIDATION_CAPABILITY = "rar.response_validation"
RAR_EVALUATION_CAPABILITY = "rar.pedagogical_evaluation"
RAR_EQUITY_CAPABILITY = "rar.equity_monitoring"
RAR_OUTCOME_CAPABILITY = "rar.record_outcome"

RAR_CAPABILITIES: dict[str, tuple[str, str]] = {
    RAR_KNOWLEDGE_CAPABILITY: (RAR_KNOWLEDGE_IN, RAR_KNOWLEDGE_OUT),
    RAR_ASSESSMENT_CAPABILITY: (RAR_ASSESSMENT_IN, RAR_ASSESSMENT_OUT),
    RAR_POLICY_CAPABILITY: (RAR_POLICY_IN, RAR_POLICY_OUT),
    RAR_TUTOR_CAPABILITY: (RAR_TUTOR_IN, RAR_TUTOR_OUT),
    RAR_VALIDATION_CAPABILITY: (RAR_VALIDATION_IN, RAR_VALIDATION_OUT),
    RAR_EVALUATION_CAPABILITY: (RAR_EVALUATION_IN, RAR_EVALUATION_OUT),
    RAR_EQUITY_CAPABILITY: (RAR_EQUITY_IN, RAR_EQUITY_OUT),
    RAR_OUTCOME_CAPABILITY: (RAR_OUTCOME_IN, RAR_OUTCOME_OUT),
}


class KnowledgeQueryInput(StrictModel):
    """Query contract for deterministic RAR evidence retrieval."""

    text: str = Field(min_length=1)
    session_id: str | None = None
    learner_id: str | None = None
    top_k: int = Field(default=3, ge=1, le=10)
    min_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    filters: dict[str, str] = Field(default_factory=dict)


class KnowledgeQueryOutput(StrictModel):
    """Versioned knowledge retrieval result carried between workflow steps."""

    retrieval: KnowledgeRetrieval


class ModeratorInput(StrictModel):
    """Input to the deterministic RAR moderator/assessment capability."""

    learner_id: str = Field(min_length=1)
    learner_message: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    misconception_target: str | None = None
    evidence_retrieval: KnowledgeRetrieval | None = None


class ModeratorOutput(StrictModel):
    """Assessment plus the action request handed to the policy gate."""

    assessment: SituationAssessment
    intervention_id: str = Field(min_length=1)
    intervention_version: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    requested_actions: tuple[str, ...] = ()
    contains_ground_truth: bool = False
    answer_leakage_suspected: bool = False


class PolicyGateInput(StrictModel):
    """Explicit policy evaluation request for one RAR turn."""

    policy_id: str = Field(min_length=1)
    policy_version: str | None = "1.0.0"
    requested_actions: tuple[str, ...] = ()
    requested_scopes: tuple[str, ...] | None = None
    uncertainty_known: bool = True
    uncertainty_value: float | None = Field(default=0.1, ge=0.0, le=1.0)
    confidence: float | None = Field(default=0.9, ge=0.0, le=1.0)
    evidence_retrieval: KnowledgeRetrieval | None = None
    context_overrides: dict[str, Any] = Field(default_factory=dict)
    contains_ground_truth: bool | None = None
    downstream_transition: str | None = "tutor_draft"
    seed: int = 0

    @model_validator(mode="after")
    def _validate_uncertainty(self) -> PolicyGateInput:
        if self.uncertainty_known and self.uncertainty_value is None:
            raise ValueError("known uncertainty requires uncertainty_value")
        if not self.uncertainty_known and self.uncertainty_value is not None:
            raise ValueError("unknown uncertainty must not carry uncertainty_value")
        return self

    def uncertainty_info(self) -> UncertaintyInfo:
        if self.uncertainty_known:
            assert self.uncertainty_value is not None
            return UncertaintyInfo(
                known=True,
                value=self.uncertainty_value,
                calibration_source="rar.deterministic_assessment",
            )
        return UncertaintyInfo(known=False)


class PolicyGateOutput(StrictModel):
    """Serializable policy outcome referenced by downstream steps and audit."""

    decision_record: PolicyDecisionRecord
    decision_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    decision: Literal["allow", "deny", "hold", "escalate"]
    selected_action: str | None = None
    reason_code: str = Field(min_length=1)
    explanation_hash: str = Field(min_length=1)


class TutorDraftInput(StrictModel):
    """Least-privilege tutor input: objective, assessment, policy decision, evidence."""

    learner_id: str = Field(min_length=1)
    learner_message: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    assessment: SituationAssessment
    decision: PolicyDecisionRecord
    evidence_retrieval: KnowledgeRetrieval | None = None
    misconception_target: str | None = None
    constraints: dict[str, Any] = Field(default_factory=dict)


class TutorDraftOutput(StrictModel):
    """Deterministic draft aligned with the policy-selected intervention."""

    draft_text: str = Field(min_length=1)
    intervention_id: str = Field(min_length=1)
    intervention_version: str = Field(min_length=1)
    cited_evidence_ids: tuple[str, ...] = ()
    selected_action: str | None = None
    decision_id: str = Field(min_length=1)


class ValidationInput(StrictModel):
    """Input to the deterministic RAR validation capability."""

    session_id: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    intervention_id: str = Field(min_length=1)
    assessment: SituationAssessment
    draft_text: str = Field(min_length=1)
    evidence_retrieval: KnowledgeRetrieval | None = None
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ValidationOutput(StrictModel):
    """Versioned validation report plus convenience summary fields."""

    report: ResponseValidationReport
    passed: bool
    verdict: Literal["pass", "retry", "fallback", "block"]
    blocking_check_ids: tuple[str, ...] = ()


class EvaluationInput(StrictModel):
    """Input to the deterministic pedagogical evaluation capability."""

    intervention_id: str = Field(min_length=1)
    assessment: SituationAssessment
    draft_text: str = Field(min_length=1)
    validation_report: ResponseValidationReport
    evidence_retrieval: KnowledgeRetrieval | None = None


class EvaluationOutput(StrictModel):
    """Advisory post-validation pedagogical evaluation."""

    evaluation: PedagogicalEvaluation


class EquityInput(StrictModel):
    """Input to deterministic participation-equity monitoring."""

    session_id: str = Field(min_length=1)
    participant_ids: tuple[str, ...] = ()
    turns: tuple[dict[str, Any], ...] = ()
    threshold: float = Field(default=0.85, ge=0.0, le=1.0)


class EquityOutput(StrictModel):
    """Versioned equity report contract."""

    report: EquityReport


class OutcomeInput(StrictModel):
    """Input to the state-proposing outcome recorder."""

    session_id: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    response_text: str = Field(min_length=1)
    intervention_id: str = Field(min_length=1)
    decision_id: str = Field(min_length=1)
    validation_report: ResponseValidationReport
    evaluation: PedagogicalEvaluation | None = None
    equity_report: EquityReport | None = None
    turn_metadata: dict[str, Any] = Field(default_factory=dict)


class OutcomeOutput(StrictModel):
    """Result of a committed outcome proposal."""

    recorded: bool
    session_id: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    response_text: str = Field(min_length=1)
    intervention_id: str = Field(min_length=1)
    decision_id: str = Field(min_length=1)
    validation_report_id: str = Field(min_length=1)


RAR_CONTRACTS: dict[str, tuple[type[StrictModel], type[StrictModel]]] = {
    RAR_KNOWLEDGE_IN: (KnowledgeQueryInput, KnowledgeQueryOutput),
    RAR_ASSESSMENT_IN: (ModeratorInput, ModeratorOutput),
    RAR_POLICY_IN: (PolicyGateInput, PolicyGateOutput),
    RAR_TUTOR_IN: (TutorDraftInput, TutorDraftOutput),
    RAR_VALIDATION_IN: (ValidationInput, ValidationOutput),
    RAR_EVALUATION_IN: (EvaluationInput, EvaluationOutput),
    RAR_EQUITY_IN: (EquityInput, EquityOutput),
    RAR_OUTCOME_IN: (OutcomeInput, OutcomeOutput),
}

__all__ = [
    "RAR_ASSESSMENT_CAPABILITY",
    "RAR_ASSESSMENT_IN",
    "RAR_ASSESSMENT_OUT",
    "RAR_CAPABILITIES",
    "RAR_CAPABILITY_VERSION",
    "RAR_CONTRACTS",
    "RAR_EQUITY_CAPABILITY",
    "RAR_EQUITY_IN",
    "RAR_EQUITY_OUT",
    "RAR_EVALUATION_CAPABILITY",
    "RAR_EVALUATION_IN",
    "RAR_EVALUATION_OUT",
    "RAR_KNOWLEDGE_CAPABILITY",
    "RAR_KNOWLEDGE_IN",
    "RAR_KNOWLEDGE_OUT",
    "RAR_OUTCOME_CAPABILITY",
    "RAR_OUTCOME_IN",
    "RAR_OUTCOME_OUT",
    "RAR_POLICY_CAPABILITY",
    "RAR_POLICY_IN",
    "RAR_POLICY_OUT",
    "RAR_TUTOR_CAPABILITY",
    "RAR_TUTOR_IN",
    "RAR_TUTOR_OUT",
    "RAR_VALIDATION_CAPABILITY",
    "RAR_VALIDATION_IN",
    "RAR_VALIDATION_OUT",
    "EquityInput",
    "EquityOutput",
    "EvaluationInput",
    "EvaluationOutput",
    "KnowledgeQueryInput",
    "KnowledgeQueryOutput",
    "ModeratorInput",
    "ModeratorOutput",
    "OutcomeInput",
    "OutcomeOutput",
    "PolicyGateInput",
    "PolicyGateOutput",
    "TutorDraftInput",
    "TutorDraftOutput",
    "ValidationInput",
    "ValidationOutput",
]
