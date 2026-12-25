"""Deterministic policy rules; no LLM calls are made here."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from amxfl.policies.interventions import InterventionDefinition
from amxfl.policies.models import PolicyContext, RuleOutcome


class PolicyRule(ABC):
    rule_id: ClassVar[str]
    version: ClassVar[str] = "1.0.0"

    @abstractmethod
    def evaluate(self, context: PolicyContext) -> RuleOutcome:
        """Return a deterministic pass/fail outcome."""

    def _outcome(self, passed: bool, code: str | None = None, message: str = "") -> RuleOutcome:
        return RuleOutcome(
            rule_id=self.rule_id,
            rule_version=self.version,
            passed=passed,
            code=code,
            message=message,
            blocking=True,
        )


class PreconditionsRule(PolicyRule):
    rule_id = "preconditions"

    def evaluate(self, context: PolicyContext) -> RuleOutcome:
        intervention = context.intervention
        if not isinstance(intervention, InterventionDefinition):
            return self._outcome(False, "intervention_missing", "No intervention definition provided")
        if not context.session.learning_objective.strip():
            return self._outcome(False, "precondition_failed", "learning_objective is empty")
        for precondition in intervention.preconditions:
            if precondition == "learning_objective_present":
                continue
            if precondition == "misconception_target_present":
                if not (context.assessment.misconception_target or "").strip():
                    return self._outcome(
                        False,
                        "precondition_failed",
                        "misconception_target is required but absent",
                    )
                continue
            return self._outcome(
                False,
                "precondition_unknown",
                f"Unknown precondition {precondition!r}",
            )
        return self._outcome(True, message="All preconditions satisfied")


class RoleBindingRule(PolicyRule):
    rule_id = "role_binding"

    def __init__(self, allowed_roles: tuple[str, ...] = ("tutor", "moderator")) -> None:
        self.allowed_roles = frozenset(allowed_roles)

    def evaluate(self, context: PolicyContext) -> RuleOutcome:
        intervention = context.intervention
        if not isinstance(intervention, InterventionDefinition):
            return self._outcome(False, "intervention_missing", "No intervention definition provided")
        if intervention.target_agent_role not in self.allowed_roles:
            return self._outcome(
                False,
                "role_not_allowed",
                f"Target role {intervention.target_agent_role!r} is not allowed by policy",
            )
        return self._outcome(True, message=f"Target role {intervention.target_agent_role!r} allowed")


class NoAnswerLeakageRule(PolicyRule):
    rule_id = "no_answer_leakage"

    def evaluate(self, context: PolicyContext) -> RuleOutcome:
        return self._outcome(True, message="Answer-leakage validation is required for this intervention")


class EvidenceRequiredRule(PolicyRule):
    rule_id = "evidence_required"

    def evaluate(self, context: PolicyContext) -> RuleOutcome:
        if not context.evidence:
            return self._outcome(
                False,
                "evidence_required",
                "Intervention requires at least one evidence item",
            )
        return self._outcome(True, message="Evidence present")


class ConstraintsRule(PolicyRule):
    rule_id = "constraints"

    def evaluate(self, context: PolicyContext) -> RuleOutcome:
        intervention = context.intervention
        if not isinstance(intervention, InterventionDefinition):
            return self._outcome(False, "intervention_missing", "No intervention definition provided")
        if not intervention.validation_criteria:
            return self._outcome(False, "constraints_missing", "Intervention has no validation criteria")
        max_chars = context.constraints.get("max_response_chars", 1200)
        if not isinstance(max_chars, int) or max_chars <= 0:
            return self._outcome(False, "constraint_invalid", "max_response_chars must be positive")
        return self._outcome(True, message="Constraints valid")


def default_rules() -> tuple[PolicyRule, ...]:
    return (
        PreconditionsRule(),
        RoleBindingRule(),
        NoAnswerLeakageRule(),
        EvidenceRequiredRule(),
        ConstraintsRule(),
    )
