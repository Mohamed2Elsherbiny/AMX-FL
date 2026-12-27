"""Versioned layered policy contracts for the AMX-FL 3.0 P3 slice.

These models are additive to the existing 2.0 ``amxfl.policies`` package. The 2.0
``PolicyEngine`` remains untouched; the P3 engine in :mod:`amxfl.policies.evaluator`
consumes the contracts below.

The three layers are deliberately explicit:

* ``StaticPolicy`` holds non-negotiable permission ceilings and prohibitions.
* ``ContextualPolicy`` holds deterministic conditions over typed context values.
* ``AdaptivePolicy`` selects among already-permitted actions using recorded evidence
  and an explicit uncertainty estimate.

All models are immutable (``StrictModel``) so a policy cannot modify itself or another
policy while a decision is being evaluated.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from amxfl.core.contracts import StrictModel
from amxfl.observability.tracing import canonical_hash

PolicyLayer = Literal["static", "contextual", "adaptive"]
PolicyOutcome = Literal["allow", "deny", "hold", "escalate"]
RuleStatus = Literal["pass", "fail", "skip", "error"]
AlternativeStatus = Literal["selected", "rejected", "considered"]
ComparisonOperator = Literal[
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "not_in",
    "exists",
    "absent",
    "is_true",
    "is_false",
]

POLICY_SCHEMA_VERSION = "1.0.0"
LAYERS: tuple[str, ...] = ("static", "contextual", "adaptive")


class PolicyError(Exception):
    """Base error for P3 policy configuration/evaluation failures."""

    code = "policy_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})

    def __str__(self) -> str:
        return self.message


class PolicyRegistryError(PolicyError):
    """Raised for invalid registry operations (duplicate/unknown versions)."""

    code = "policy_registry_error"


class PolicyPromotionError(PolicyError):
    """Raised when a candidate cannot be promoted or rolled back."""

    code = "policy_promotion_error"


class UncertaintyInfo(StrictModel):
    """Explicit uncertainty estimate or an explicit unknown marker.

    A decision that requires uncertainty but receives ``known=False`` (or no
    ``UncertaintyInfo`` at all) fails closed rather than guessing.
    """

    schema_version: Literal["1.0.0"] = "1.0.0"
    known: bool
    value: float | None = Field(default=None, ge=0.0, le=1.0)
    calibration_source: str | None = None

    @model_validator(mode="after")
    def _validate_known_value(self) -> UncertaintyInfo:
        if self.known and self.value is None:
            raise ValueError("known uncertainty requires a value")
        if not self.known and self.value is not None:
            raise ValueError("unknown uncertainty must not carry a value")
        return self


class PolicyContextRef(StrictModel):
    """Revision reference for one typed state scope used by a decision."""

    scope: str = Field(min_length=1)
    scope_id: str = Field(min_length=1)
    revision: int = Field(ge=0)


class EvidenceReference(StrictModel):
    """Content-minimized reference to evidence used by a decision."""

    evidence_id: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    source: str | None = None


class StaticPolicy(StrictModel):
    """Non-negotiable constraints; no higher layer can override a failure."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    allowed_actions: tuple[str, ...]
    forbidden_actions: tuple[str, ...] = ()
    forbidden_scopes: tuple[str, ...] = ()
    required_context_fields: tuple[str, ...] = ()
    require_evidence: bool = False
    forbid_answer_leakage: bool = False
    answer_leakage_field: str = "contains_ground_truth"

    @model_validator(mode="after")
    def _validate_action_sets(self) -> StaticPolicy:
        if not self.allowed_actions:
            raise ValueError("StaticPolicy.allowed_actions must declare a permission ceiling")
        if len(set(self.allowed_actions)) != len(self.allowed_actions):
            raise ValueError("StaticPolicy.allowed_actions must be unique")
        overlap = set(self.allowed_actions) & set(self.forbidden_actions)
        if overlap:
            raise ValueError(
                "StaticPolicy.forbidden_actions must not overlap allowed_actions: "
                + ", ".join(sorted(overlap))
            )
        return self

    @property
    def config_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


class ContextCondition(StrictModel):
    """One deterministic condition over a dotted path in the typed context."""

    condition_id: str = Field(min_length=1)
    version: str = "1.0.0"
    field: str = Field(min_length=1)
    operator: ComparisonOperator
    value: Any = None
    effect: Literal["none", "deny", "hold", "escalate"] = "none"
    reason: str = ""
    required: bool = True

    @model_validator(mode="after")
    def _validate_operator_value(self) -> ContextCondition:
        needs_value = {
            "eq",
            "ne",
            "gt",
            "gte",
            "lt",
            "lte",
            "in",
            "not_in",
        }
        if self.operator in needs_value and self.value is None:
            raise ValueError(
                f"context condition {self.condition_id!r} operator {self.operator!r} "
                "requires a value"
            )
        return self


class ContextualPolicy(StrictModel):
    """Deterministic conditions over typed context revisions/evidence."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    conditions: tuple[ContextCondition, ...] = ()
    restrict_actions: tuple[str, ...] | None = None

    @model_validator(mode="after")
    def _validate_conditions(self) -> ContextualPolicy:
        ids = [condition.condition_id for condition in self.conditions]
        if len(ids) != len(set(ids)):
            raise ValueError("ContextualPolicy condition_id values must be unique")
        if self.restrict_actions is not None:
            if not self.restrict_actions:
                raise ValueError("ContextualPolicy.restrict_actions must not be empty when set")
            if len(set(self.restrict_actions)) != len(self.restrict_actions):
                raise ValueError("ContextualPolicy.restrict_actions must be unique")
        return self

    @property
    def config_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


class AdaptiveCandidate(StrictModel):
    """One already-permitted action the adaptive layer may select."""

    action: str = Field(min_length=1)
    utility: float
    required_evidence: tuple[str, ...] = ()
    min_confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class AdaptivePolicy(StrictModel):
    """Versioned selection among permitted actions using evidence/uncertainty."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    enabled: bool = True
    candidates: tuple[AdaptiveCandidate, ...]
    uncertainty_threshold: float = Field(ge=0.0, le=1.0)
    require_uncertainty: bool = True
    tie_break: Literal["action_name", "declared_order"] = "action_name"
    required_context_fields: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_candidates(self) -> AdaptivePolicy:
        if not self.candidates:
            raise ValueError("AdaptivePolicy.candidates must not be empty")
        actions = [candidate.action for candidate in self.candidates]
        if len(actions) != len(set(actions)):
            raise ValueError("AdaptivePolicy candidate actions must be unique")
        return self

    @property
    def config_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


class LayeredPolicy(StrictModel):
    """An immutable, versioned bundle of the three policy layers."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    static: StaticPolicy
    contextual: ContextualPolicy
    adaptive: AdaptivePolicy
    description: str = ""

    @model_validator(mode="after")
    def _validate_layer_identity(self) -> LayeredPolicy:
        if self.static.policy_id != self.policy_id:
            raise ValueError("static layer policy_id must match bundle policy_id")
        if self.contextual.policy_id != self.policy_id:
            raise ValueError("contextual layer policy_id must match bundle policy_id")
        if self.adaptive.policy_id != self.policy_id:
            raise ValueError("adaptive layer policy_id must match bundle policy_id")
        return self

    @property
    def layer_versions(self) -> dict[str, str]:
        return {
            "static": self.static.version,
            "contextual": self.contextual.version,
            "adaptive": self.adaptive.version,
        }

    @property
    def config_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


class PolicyEvaluationInput(StrictModel):
    """Complete, explicit input to a deterministic layered policy decision."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    policy_version: str | None = None
    context_refs: tuple[PolicyContextRef, ...] = ()
    evidence: tuple[EvidenceReference, ...] = ()
    context: dict[str, Any] = Field(default_factory=dict)
    requested_actions: tuple[str, ...] = ()
    requested_scopes: tuple[str, ...] = ()
    uncertainty: UncertaintyInfo | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    seed: int = 0

    @property
    def input_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return canonical_hash(payload)

    @property
    def evidence_ids(self) -> frozenset[str]:
        return frozenset(item.evidence_id for item in self.evidence)


class RuleOutcomeRecord(StrictModel):
    """Per-rule outcome retained in the decision record."""

    layer: PolicyLayer
    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    rule_version: str = Field(min_length=1)
    status: RuleStatus
    code: str | None = None
    message: str = ""
    blocking: bool = True


class ActionAlternative(StrictModel):
    """One considered action with its status and deterministic reason."""

    action: str = Field(min_length=1)
    status: AlternativeStatus
    reason: str = Field(min_length=1)
    utility: float | None = None


class PolicyDecisionRecord(StrictModel):
    """Auditable decision record from which the explanation is derived."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    decision_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    policy_version: str | None = None
    layer_versions: dict[str, str] = Field(default_factory=dict)
    config_hash: str = Field(min_length=1)
    input_context_refs: tuple[PolicyContextRef, ...] = ()
    evidence_refs: tuple[EvidenceReference, ...] = ()
    input_hash: str = Field(min_length=1)
    requested_actions: tuple[str, ...] = ()
    rule_outcomes: tuple[RuleOutcomeRecord, ...] = ()
    alternatives: tuple[ActionAlternative, ...] = ()
    selected_action: str | None = None
    uncertainty: UncertaintyInfo = Field(
        default_factory=lambda: UncertaintyInfo(known=False)
    )
    decision: PolicyOutcome
    reason_code: str = Field(min_length=1)
    explanation: str = ""
    explanation_hash: str = ""
    downstream_transition: str | None = None
    supplemental_rationale: str | None = None

    def fingerprint(self) -> str:
        """Stable replay fingerprint; excludes generated IDs and free text."""
        payload = {
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "layer_versions": self.layer_versions,
            "config_hash": self.config_hash,
            "input_hash": self.input_hash,
            "requested_actions": list(self.requested_actions),
            "selected_action": self.selected_action,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "uncertainty": self.uncertainty.model_dump(mode="json"),
            "rule_outcomes": [
                {
                    "layer": outcome.layer,
                    "rule_id": outcome.rule_id,
                    "rule_version": outcome.rule_version,
                    "status": outcome.status,
                    "code": outcome.code,
                    "blocking": outcome.blocking,
                }
                for outcome in self.rule_outcomes
            ],
            "alternatives": [
                {
                    "action": alternative.action,
                    "status": alternative.status,
                    "reason": alternative.reason,
                    "utility": alternative.utility,
                }
                for alternative in self.alternatives
            ],
        }
        return canonical_hash(payload)


class PolicyEvaluationReport(StrictModel):
    """Offline/shadow evaluation evidence required before promotion."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    report_id: str = Field(min_length=1)
    candidate_hash: str = Field(min_length=1)
    metrics: dict[str, float] = Field(default_factory=dict)
    recommendation: Literal["promote", "reject"]
    notes: str = ""


def compute_candidate_hash(
    *,
    policy_id: str,
    target_version: str,
    static: StaticPolicy,
    contextual: ContextualPolicy,
    adaptive: AdaptivePolicy,
) -> str:
    """Canonical hash of a candidate policy artifact (excluding its report/diff)."""
    return canonical_hash(
        {
            "policy_id": policy_id,
            "target_version": target_version,
            "static": static.model_dump(mode="json"),
            "contextual": contextual.model_dump(mode="json"),
            "adaptive": adaptive.model_dump(mode="json"),
        }
    )


class PolicyCandidate(StrictModel):
    """Candidate policy artifact plus its evaluation report and diff."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    candidate_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    target_version: str = Field(min_length=1)
    static: StaticPolicy
    contextual: ContextualPolicy
    adaptive: AdaptivePolicy
    evaluation_report: PolicyEvaluationReport
    diff: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_identity(self) -> PolicyCandidate:
        if self.static.policy_id != self.policy_id:
            raise ValueError("candidate static policy_id mismatch")
        if self.contextual.policy_id != self.policy_id:
            raise ValueError("candidate contextual policy_id mismatch")
        if self.adaptive.policy_id != self.policy_id:
            raise ValueError("candidate adaptive policy_id mismatch")
        if self.evaluation_report.candidate_hash != self.artifact_hash:
            raise ValueError(
                "evaluation_report.candidate_hash must match the candidate artifact hash"
            )
        return self

    @property
    def artifact_hash(self) -> str:
        return compute_candidate_hash(
            policy_id=self.policy_id,
            target_version=self.target_version,
            static=self.static,
            contextual=self.contextual,
            adaptive=self.adaptive,
        )

    @classmethod
    def create(
        cls,
        *,
        candidate_id: str,
        policy_id: str,
        target_version: str,
        static: StaticPolicy,
        contextual: ContextualPolicy,
        adaptive: AdaptivePolicy,
        report_id: str,
        metrics: dict[str, float],
        recommendation: Literal["promote", "reject"] = "promote",
        notes: str = "",
        diff: dict[str, Any] | None = None,
    ) -> PolicyCandidate:
        """Build a candidate with a report hash bound to the artifact."""
        artifact_hash = compute_candidate_hash(
            policy_id=policy_id,
            target_version=target_version,
            static=static,
            contextual=contextual,
            adaptive=adaptive,
        )
        return cls(
            candidate_id=candidate_id,
            policy_id=policy_id,
            target_version=target_version,
            static=static,
            contextual=contextual,
            adaptive=adaptive,
            evaluation_report=PolicyEvaluationReport(
                report_id=report_id,
                candidate_hash=artifact_hash,
                metrics=metrics,
                recommendation=recommendation,
                notes=notes,
            ),
            diff=diff or {},
        )

    def to_policy(self) -> LayeredPolicy:
        return LayeredPolicy(
            policy_id=self.policy_id,
            version=self.target_version,
            static=self.static,
            contextual=self.contextual,
            adaptive=self.adaptive,
        )


class PolicyVersionRecord(StrictModel):
    """Immutable audit entry for a promotion or rollback operation."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    operation: Literal["promote", "rollback"]
    policy_id: str = Field(min_length=1)
    from_version: str | None = None
    to_version: str = Field(min_length=1)
    candidate_id: str | None = None
    candidate_hash: str | None = None
    evaluation_report_hash: str | None = None
    approval_id: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    diff_hash: str | None = None


__all__ = [
    "LAYERS",
    "POLICY_SCHEMA_VERSION",
    "ActionAlternative",
    "AdaptiveCandidate",
    "AdaptivePolicy",
    "AlternativeStatus",
    "ComparisonOperator",
    "ContextCondition",
    "ContextualPolicy",
    "EvidenceReference",
    "LayeredPolicy",
    "PolicyCandidate",
    "PolicyContextRef",
    "PolicyDecisionRecord",
    "PolicyError",
    "PolicyEvaluationInput",
    "PolicyEvaluationReport",
    "PolicyLayer",
    "PolicyOutcome",
    "PolicyPromotionError",
    "PolicyRegistryError",
    "PolicyVersionRecord",
    "RuleOutcomeRecord",
    "RuleStatus",
    "StaticPolicy",
    "UncertaintyInfo",
    "compute_candidate_hash",
]
