"""Deterministic policy engine for intervention selection/authorization."""
from __future__ import annotations

from collections.abc import Sequence

from amxfl.policies.interventions import (
    CatalogValidationError,
    InterventionDefinition,
    InterventionRegistry,
)
from amxfl.policies.models import PolicyContext, PolicyDecision, RuleOutcome
from amxfl.policies.rules import PolicyRule, default_rules


class PolicyEngine:
    """Evaluates deterministic rules against a selected intervention."""

    policy_version = "1.0.0"

    def __init__(
        self,
        interventions: InterventionRegistry,
        rules: Sequence[PolicyRule] | None = None,
    ) -> None:
        self.interventions = interventions
        self._rules: dict[str, PolicyRule] = {
            rule.rule_id: rule for rule in (rules if rules is not None else default_rules())
        }

    def register_rule(self, rule: PolicyRule) -> None:
        """Register or replace a deterministic policy rule by id."""
        self._rules[rule.rule_id] = rule

    def rule_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._rules))

    def evaluate(
        self,
        context: PolicyContext,
        *,
        intervention_id: str | None = None,
    ) -> PolicyDecision:
        if not context.assessment.intervention_required:
            outcome = RuleOutcome(
                rule_id="intervention_required",
                rule_version="1.0.0",
                passed=False,
                code="no_intervention",
                message="Assessment indicates no intervention is required",
                blocking=False,
            )
            return PolicyDecision(
                trace_id=context.trace_id,
                decision="no_intervention",
                policy_version=self.policy_version,
                outcomes=(outcome,),
            )

        candidate_id = intervention_id or context.assessment.recommended_intervention_id
        if not candidate_id:
            outcome = RuleOutcome(
                rule_id="intervention_selection",
                rule_version="1.0.0",
                passed=False,
                code="intervention_missing",
                message="Assessment did not recommend an intervention",
            )
            return PolicyDecision(
                trace_id=context.trace_id,
                decision="deny",
                policy_version=self.policy_version,
                selected_rule_ids=("intervention_selection",),
                outcomes=(outcome,),
            )

        try:
            intervention = self.interventions.get(candidate_id)
        except CatalogValidationError as exc:
            outcome = RuleOutcome(
                rule_id="catalog",
                rule_version=self.policy_version,
                passed=False,
                code="unknown_intervention",
                message=str(exc),
            )
            return PolicyDecision(
                trace_id=context.trace_id,
                decision="deny",
                policy_version=self.policy_version,
                selected_rule_ids=("catalog",),
                outcomes=(outcome,),
            )

        rule_context = context.model_copy(update={"intervention": intervention})
        outcomes: list[RuleOutcome] = []
        selected_rule_ids: list[str] = []
        for policy_id in dict.fromkeys(intervention.applicable_policy_ids):
            selected_rule_ids.append(policy_id)
            rule = self._rules.get(policy_id)
            if rule is None:
                outcomes.append(
                    RuleOutcome(
                        rule_id=policy_id,
                        rule_version="unknown",
                        passed=False,
                        code="missing_rule",
                        message=f"No policy rule registered for {policy_id!r}",
                    )
                )
                break
            try:
                outcome = rule.evaluate(rule_context)
            except Exception as exc:  # explicit rule failure, never silent
                outcome = RuleOutcome(
                    rule_id=policy_id,
                    rule_version=rule.version,
                    passed=False,
                    code="rule_error",
                    message=f"{type(exc).__name__}: {exc}",
                )
            outcomes.append(outcome)
            if not outcome.passed and outcome.blocking:
                break

        allowed = bool(outcomes) and all(o.passed or not o.blocking for o in outcomes)
        constraints = dict(context.constraints)
        if "no_answer_leakage" in intervention.applicable_policy_ids:
            constraints.setdefault("forbid_answer_leakage", True)
        if "evidence_required" in intervention.applicable_policy_ids:
            constraints.setdefault("require_evidence_grounding", True)
        constraints.setdefault("max_response_chars", 1200)
        return PolicyDecision(
            trace_id=context.trace_id,
            decision="allow" if allowed else "deny",
            policy_version=self.policy_version,
            intervention_id=intervention.intervention_id,
            intervention_version=intervention.version,
            selected_rule_ids=tuple(selected_rule_ids),
            outcomes=tuple(outcomes),
            constraints=constraints,
        )

    def resolve_intervention(self, decision: PolicyDecision) -> InterventionDefinition | None:
        if decision.decision != "allow" or decision.intervention_id is None:
            return None
        return self.interventions.get(decision.intervention_id, decision.intervention_version)
