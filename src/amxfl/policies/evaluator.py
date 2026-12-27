"""Deterministic three-layer policy evaluation for AMX-FL 3.0 P3.

Evaluation order is fixed and fail-closed:

1. Resolve the exact policy version (missing/unknown => ``deny``).
2. Static layer (non-negotiable; a failure short-circuits all higher layers).
3. Contextual layer (deterministic conditions; missing required input => ``hold``).
4. Adaptive layer (select among already-permitted actions; missing/unsafe
   uncertainty => ``hold``).

The adaptive layer can only select an action that is both requested by the task and
inside the static permission ceiling. It can never invent an action, widen scope, or
override a static denial. Every returned record carries a deterministic explanation.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from amxfl.observability.tracing import canonical_hash
from amxfl.policies.explanation import with_explanation
from amxfl.policies.layered import (
    ActionAlternative,
    AdaptiveCandidate,
    ComparisonOperator,
    LayeredPolicy,
    PolicyDecisionRecord,
    PolicyEvaluationInput,
    PolicyOutcome,
    RuleOutcomeRecord,
    RuleStatus,
    UncertaintyInfo,
)
from amxfl.policies.registry import PolicyRegistry

_MISSING = object()


def _resolve_field(context: Mapping[str, Any], path: str) -> Any:
    """Resolve a dotted path in the typed context, returning ``_MISSING`` if absent."""
    current: Any = context
    for part in path.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            return _MISSING
    return current


def _compare(actual: Any, operator: ComparisonOperator, expected: Any) -> bool:
    if operator == "eq":
        return bool(actual == expected)
    if operator == "ne":
        return bool(actual != expected)
    if operator in {"gt", "gte", "lt", "lte"}:
        if isinstance(actual, bool) or not isinstance(actual, int | float):
            raise TypeError(f"ordered comparison requires a number, got {type(actual).__name__}")
        if isinstance(expected, bool) or not isinstance(expected, int | float):
            raise TypeError(
                f"ordered comparison value must be a number, got {type(expected).__name__}"
            )
        if operator == "gt":
            return actual > expected
        if operator == "gte":
            return actual >= expected
        if operator == "lt":
            return actual < expected
        return actual <= expected
    if operator in {"in", "not_in"}:
        if not isinstance(expected, (list, tuple, set, frozenset)):
            raise TypeError("'in'/'not_in' comparison value must be a collection")
        contained = actual in expected
        return contained if operator == "in" else not contained
    if operator == "exists":
        return actual is not _MISSING and actual is not None
    if operator == "absent":
        return actual is _MISSING or actual is None
    if operator == "is_true":
        return actual is True
    if operator == "is_false":
        return actual is False
    raise ValueError(f"unsupported comparison operator {operator!r}")


def _deterministic_decision_id(request: PolicyEvaluationInput, policy: LayeredPolicy | None) -> str:
    seed = "|".join(
        (
            request.input_hash,
            policy.policy_id if policy is not None else request.policy_id,
            policy.version if policy is not None else "missing",
        )
    )
    return "poldec_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def _rule(
    *,
    layer: str,
    policy: LayeredPolicy | None,
    policy_id: str,
    policy_version: str,
    rule_id: str,
    status: RuleStatus,
    code: str | None = None,
    message: str = "",
    blocking: bool = True,
    rule_version: str = "1.0.0",
) -> RuleOutcomeRecord:
    return RuleOutcomeRecord(
        layer=layer,  # type: ignore[arg-type]
        policy_id=policy.policy_id if policy is not None else policy_id,
        policy_version=policy_version,
        rule_id=rule_id,
        rule_version=rule_version,
        status=status,
        code=code,
        message=message,
        blocking=blocking,
    )


class LayeredPolicyEvaluator:
    """Evaluate immutable layered policies with explicit, reproducible records."""

    def __init__(self, registry: PolicyRegistry | None = None) -> None:
        self.registry = registry

    def evaluate(
        self,
        request: PolicyEvaluationInput,
        *,
        policy: LayeredPolicy | None = None,
        downstream_transition: str | None = None,
        supplemental_rationale: str | None = None,
    ) -> PolicyDecisionRecord:
        if request.policy_version is None:
            return self._resolution_failure(
                request,
                None,
                "policy_version_missing",
                "Required policy version is missing",
            )
        resolved: LayeredPolicy | None = policy
        if resolved is not None:
            if request.policy_version != resolved.version:
                return self._resolution_failure(
                    request,
                    resolved,
                    "policy_version_mismatch",
                    "Requested policy version does not match the supplied policy artifact",
                )
        else:
            if self.registry is None:
                return self._resolution_failure(
                    request,
                    None,
                    "policy_version_unknown",
                    "No policy registry is configured",
                )
            resolved = self.registry.try_get(request.policy_id, request.policy_version)
            if resolved is None:
                return self._resolution_failure(
                    request,
                    None,
                    "policy_version_unknown",
                    f"Unknown policy {request.policy_id!r} version {request.policy_version!r}",
                )

        assert resolved is not None
        uncertainty = request.uncertainty or UncertaintyInfo(known=False)
        outcomes: list[RuleOutcomeRecord] = []

        static_outcomes, static_decision, static_reason = self._evaluate_static(
            resolved, request
        )
        outcomes.extend(static_outcomes)
        if static_decision is not None:
            outcomes.extend(
                self._skipped_higher_layers(resolved, ("contextual", "adaptive"), "static_denied")
            )
            return self._build_record(
                request,
                resolved,
                outcomes,
                decision=static_decision,
                reason_code=static_reason or "static_denied",
                alternatives=(),
                selected_action=None,
                uncertainty=uncertainty,
                downstream_transition=downstream_transition,
                supplemental_rationale=supplemental_rationale,
            )

        contextual_outcomes, contextual_decision, contextual_reason = self._evaluate_contextual(
            resolved, request
        )
        outcomes.extend(contextual_outcomes)
        if contextual_decision is not None:
            outcomes.extend(
                self._skipped_higher_layers(resolved, ("adaptive",), "contextual_terminal")
            )
            return self._build_record(
                request,
                resolved,
                outcomes,
                decision=contextual_decision,
                reason_code=contextual_reason or "contextual_terminal",
                alternatives=(),
                selected_action=None,
                uncertainty=uncertainty,
                downstream_transition=downstream_transition,
                supplemental_rationale=supplemental_rationale,
            )

        adaptive_outcomes, adaptive_decision, adaptive_reason, selected, alternatives = (
            self._evaluate_adaptive(resolved, request, uncertainty)
        )
        outcomes.extend(adaptive_outcomes)
        if adaptive_decision is not None:
            return self._build_record(
                request,
                resolved,
                outcomes,
                decision=adaptive_decision,
                reason_code=adaptive_reason or "adaptive_terminal",
                alternatives=alternatives,
                selected_action=selected,
                uncertainty=uncertainty,
                downstream_transition=downstream_transition,
                supplemental_rationale=supplemental_rationale,
            )

        return self._build_record(
            request,
            resolved,
            outcomes,
            decision="allow",
            reason_code="allowed",
            alternatives=alternatives,
            selected_action=selected,
            uncertainty=uncertainty,
            downstream_transition=downstream_transition,
            supplemental_rationale=supplemental_rationale,
        )

    # -- layer evaluation --------------------------------------------------------

    def _evaluate_static(
        self, policy: LayeredPolicy, request: PolicyEvaluationInput
    ) -> tuple[list[RuleOutcomeRecord], PolicyOutcome | None, str | None]:
        static = policy.static
        version = static.version
        outcomes: list[RuleOutcomeRecord] = []

        def add(
            rule_id: str,
            passed: bool,
            code: str,
            message: str = "",
            *,
            blocking: bool = True,
        ) -> None:
            outcomes.append(
                _rule(
                    layer="static",
                    policy=policy,
                    policy_id=policy.policy_id,
                    policy_version=version,
                    rule_id=rule_id,
                    status="pass" if passed else "fail",
                    code=code,
                    message=message,
                    blocking=blocking,
                )
            )

        requested = set(request.requested_actions)
        forbidden = sorted(requested & set(static.forbidden_actions))
        add(
            "forbidden_actions",
            not forbidden,
            "action_forbidden" if forbidden else "no_forbidden_actions",
            f"Requested forbidden actions: {', '.join(forbidden)}" if forbidden else "",
        )
        not_permitted = sorted(requested - set(static.allowed_actions))
        add(
            "allowed_actions",
            not not_permitted,
            "action_not_permitted" if not_permitted else "within_permission_ceiling",
            (
                f"Actions outside the static permission ceiling: {', '.join(not_permitted)}"
                if not_permitted
                else ""
            ),
        )
        forbidden_scopes = sorted(set(request.requested_scopes) & set(static.forbidden_scopes))
        add(
            "forbidden_scopes",
            not forbidden_scopes,
            "scope_forbidden" if forbidden_scopes else "no_forbidden_scopes",
            (
                f"Requested forbidden scopes: {', '.join(forbidden_scopes)}"
                if forbidden_scopes
                else ""
            ),
        )
        missing_fields = sorted(
            field
            for field in static.required_context_fields
            if _resolve_field(request.context, field) is _MISSING
        )
        add(
            "required_context_fields",
            not missing_fields,
            "static_context_missing" if missing_fields else "context_complete",
            (
                f"Missing required context fields: {', '.join(missing_fields)}"
                if missing_fields
                else ""
            ),
        )
        if static.require_evidence:
            add(
                "require_evidence",
                bool(request.evidence),
                "evidence_missing" if not request.evidence else "evidence_present",
                "No evidence references were supplied" if not request.evidence else "",
            )
        else:
            add("require_evidence", True, "evidence_not_required", blocking=False)

        if static.forbid_answer_leakage:
            leakage_value = _resolve_field(request.context, static.answer_leakage_field)
            if leakage_value is _MISSING:
                add(
                    "forbid_answer_leakage",
                    False,
                    "answer_leakage_unknown",
                    f"Required leakage field {static.answer_leakage_field!r} is missing",
                )
            elif leakage_value is True:
                add(
                    "forbid_answer_leakage",
                    False,
                    "answer_leakage",
                    f"Context field {static.answer_leakage_field!r} indicates answer leakage",
                )
            else:
                add("forbid_answer_leakage", True, "no_answer_leakage")
        else:
            add("forbid_answer_leakage", True, "leakage_check_not_required", blocking=False)

        failures = [
            outcome
            for outcome in outcomes
            if outcome.status == "fail" and outcome.blocking
        ]
        if failures:
            return outcomes, "deny", failures[0].code
        return outcomes, None, None

    def _evaluate_contextual(
        self, policy: LayeredPolicy, request: PolicyEvaluationInput
    ) -> tuple[list[RuleOutcomeRecord], PolicyOutcome | None, str | None]:
        contextual = policy.contextual
        version = contextual.version
        outcomes: list[RuleOutcomeRecord] = []

        def add(
            rule_id: str,
            status: RuleStatus,
            code: str,
            message: str = "",
            *,
            blocking: bool = True,
            rule_version: str = "1.0.0",
        ) -> None:
            outcomes.append(
                _rule(
                    layer="contextual",
                    policy=policy,
                    policy_id=policy.policy_id,
                    policy_version=version,
                    rule_id=rule_id,
                    rule_version=rule_version,
                    status=status,
                    code=code,
                    message=message,
                    blocking=blocking,
                )
            )

        if contextual.restrict_actions is not None:
            disallowed = sorted(
                set(request.requested_actions) - set(contextual.restrict_actions)
            )
            if disallowed:
                add(
                    "restrict_actions",
                    "fail",
                    "action_restricted",
                    f"Contextual policy excludes actions: {', '.join(disallowed)}",
                )
                return outcomes, "deny", "action_restricted"
            add("restrict_actions", "pass", "actions_within_contextual_restriction")

        if not contextual.conditions:
            add("conditions", "pass", "no_conditions", blocking=False)
            return outcomes, None, None

        for condition in contextual.conditions:
            actual = _resolve_field(request.context, condition.field)
            if actual is _MISSING:
                if condition.required:
                    add(
                        condition.condition_id,
                        "fail",
                        "contextual_input_missing",
                        f"Required context field {condition.field!r} is missing",
                        rule_version=condition.version,
                    )
                    return outcomes, "hold", "contextual_input_missing"
                add(
                    condition.condition_id,
                    "skip",
                    "contextual_input_absent",
                    f"Optional context field {condition.field!r} is absent",
                    blocking=False,
                    rule_version=condition.version,
                )
                continue
            try:
                matched = _compare(actual, condition.operator, condition.value)
            except (TypeError, ValueError) as exc:
                add(
                    condition.condition_id,
                    "error",
                    "contextual_evaluation_error",
                    str(exc),
                    rule_version=condition.version,
                )
                return outcomes, "hold", "contextual_evaluation_error"
            if not matched:
                add(
                    condition.condition_id,
                    "pass",
                    "condition_false",
                    condition.reason,
                    blocking=False,
                    rule_version=condition.version,
                )
                continue
            add(
                condition.condition_id,
                "pass",
                "condition_true",
                condition.reason,
                blocking=False,
                rule_version=condition.version,
            )
            if condition.effect == "deny":
                return outcomes, "deny", "contextual_deny"
            if condition.effect == "hold":
                return outcomes, "hold", "contextual_hold"
            if condition.effect == "escalate":
                return outcomes, "escalate", "contextual_escalate"
        return outcomes, None, None

    def _evaluate_adaptive(
        self,
        policy: LayeredPolicy,
        request: PolicyEvaluationInput,
        uncertainty: UncertaintyInfo,
    ) -> tuple[
        list[RuleOutcomeRecord],
        PolicyOutcome | None,
        str | None,
        str | None,
        tuple[ActionAlternative, ...],
    ]:
        adaptive = policy.adaptive
        version = adaptive.version
        outcomes: list[RuleOutcomeRecord] = []

        def add(
            rule_id: str,
            status: RuleStatus,
            code: str,
            message: str = "",
            *,
            blocking: bool = True,
        ) -> None:
            outcomes.append(
                _rule(
                    layer="adaptive",
                    policy=policy,
                    policy_id=policy.policy_id,
                    policy_version=version,
                    rule_id=rule_id,
                    status=status,
                    code=code,
                    message=message,
                    blocking=blocking,
                )
            )

        if not adaptive.enabled:
            add("selection", "skip", "adaptive_disabled", blocking=False)
            return outcomes, None, None, None, ()

        missing_fields = sorted(
            field
            for field in adaptive.required_context_fields
            if _resolve_field(request.context, field) is _MISSING
        )
        if missing_fields:
            add(
                "required_context_fields",
                "fail",
                "adaptive_input_missing",
                f"Missing required context fields: {', '.join(missing_fields)}",
            )
            return outcomes, "hold", "adaptive_input_missing", None, ()

        if adaptive.require_uncertainty and not uncertainty.known:
            add(
                "uncertainty",
                "fail",
                "uncertainty_unknown",
                "Adaptive selection requires a known uncertainty estimate",
            )
            return outcomes, "hold", "uncertainty_unknown", None, ()

        if uncertainty.known and uncertainty.value is not None:
            if uncertainty.value > adaptive.uncertainty_threshold:
                add(
                    "uncertainty",
                    "fail",
                    "uncertainty_exceeds_threshold",
                    (
                        f"Uncertainty {uncertainty.value:.4f} exceeds threshold "
                        f"{adaptive.uncertainty_threshold:.4f}"
                    ),
                )
                return outcomes, "hold", "uncertainty_exceeds_threshold", None, ()
            add(
                "uncertainty",
                "pass",
                "uncertainty_within_threshold",
                blocking=False,
            )
        else:
            add("uncertainty", "pass", "uncertainty_not_required", blocking=False)

        if not request.requested_actions:
            add(
                "selection",
                "fail",
                "no_actions_requested",
                "Adaptive selection requires at least one requested action",
            )
            return outcomes, "hold", "no_actions_requested", None, ()

        static_ceiling = set(policy.static.allowed_actions)
        contextual_restriction = (
            set(policy.contextual.restrict_actions)
            if policy.contextual.restrict_actions is not None
            else None
        )
        evidence_ids = request.evidence_ids

        reasons: dict[int, str] = {}
        eligible: list[tuple[int, AdaptiveCandidate]] = []
        for index, candidate in enumerate(adaptive.candidates):
            if candidate.action not in request.requested_actions:
                reasons[index] = "action_not_requested"
                continue
            if candidate.action not in static_ceiling:
                reasons[index] = "action_not_permitted"
                continue
            if (
                contextual_restriction is not None
                and candidate.action not in contextual_restriction
            ):
                reasons[index] = "action_restricted"
                continue
            missing_evidence = sorted(set(candidate.required_evidence) - evidence_ids)
            if missing_evidence:
                reasons[index] = "required_evidence_missing"
                continue
            if candidate.min_confidence is not None:
                if request.confidence is None:
                    reasons[index] = "confidence_unavailable"
                    continue
                if request.confidence < candidate.min_confidence:
                    reasons[index] = "confidence_below_minimum"
                    continue
            eligible.append((index, candidate))

        candidate_actions = {candidate.action for candidate in adaptive.candidates}
        extra_actions = [
            action
            for action in request.requested_actions
            if action not in candidate_actions
        ]

        if not eligible:
            alternatives = tuple(
                ActionAlternative(
                    action=candidate.action,
                    status="rejected",
                    reason=reasons[index],
                    utility=candidate.utility,
                )
                for index, candidate in enumerate(adaptive.candidates)
            ) + tuple(
                ActionAlternative(
                    action=action,
                    status="considered",
                    reason="not_evaluated_by_adaptive",
                )
                for action in extra_actions
            )
            add(
                "selection",
                "fail",
                "no_permitted_candidate",
                "No adaptive candidate is both permitted and supported by the required evidence",
            )
            return outcomes, "hold", "no_permitted_candidate", None, alternatives

        if adaptive.tie_break == "action_name":
            ordered = sorted(eligible, key=lambda item: (-item[1].utility, item[1].action))
        else:
            ordered = sorted(eligible, key=lambda item: (-item[1].utility, item[0]))
        selected_index, selected = ordered[0]

        alternatives_list: list[ActionAlternative] = []
        for index, candidate in enumerate(adaptive.candidates):
            if index == selected_index:
                alternatives_list.append(
                    ActionAlternative(
                        action=candidate.action,
                        status="selected",
                        reason="highest_utility",
                        utility=candidate.utility,
                    )
                )
            elif index in reasons:
                alternatives_list.append(
                    ActionAlternative(
                        action=candidate.action,
                        status="rejected",
                        reason=reasons[index],
                        utility=candidate.utility,
                    )
                )
            else:
                reason = (
                    "lower_utility"
                    if candidate.utility < selected.utility
                    else "tie_break"
                )
                alternatives_list.append(
                    ActionAlternative(
                        action=candidate.action,
                        status="rejected",
                        reason=reason,
                        utility=candidate.utility,
                    )
                )
        for action in extra_actions:
            alternatives_list.append(
                ActionAlternative(
                    action=action,
                    status="considered",
                    reason="not_evaluated_by_adaptive",
                )
            )

        add(
            "selection",
            "pass",
            "adaptive_selected",
            f"Selected action {selected.action!r}",
            blocking=False,
        )
        return (
            outcomes,
            "allow",
            "adaptive_selected",
            selected.action,
            tuple(alternatives_list),
        )

    # -- record construction -----------------------------------------------------

    def _skipped_higher_layers(
        self,
        policy: LayeredPolicy,
        layers: tuple[str, ...],
        code: str,
    ) -> tuple[RuleOutcomeRecord, ...]:
        skipped: list[RuleOutcomeRecord] = []
        for layer in layers:
            if layer == "contextual":
                version = policy.contextual.version
            elif layer == "adaptive":
                version = policy.adaptive.version
            else:
                version = policy.version
            skipped.append(
                _rule(
                    layer=layer,
                    policy=policy,
                    policy_id=policy.policy_id,
                    policy_version=version,
                    rule_id=f"{layer}.layer",
                    status="skip",
                    code=code,
                    message=f"{layer} layer not evaluated because a lower layer was terminal",
                    blocking=False,
                )
            )
        return tuple(skipped)

    def _resolution_failure(
        self,
        request: PolicyEvaluationInput,
        policy: LayeredPolicy | None,
        code: str,
        message: str,
    ) -> PolicyDecisionRecord:
        outcomes = (
            _rule(
                layer="static",
                policy=policy,
                policy_id=request.policy_id,
                policy_version=request.policy_version or "missing",
                rule_id="policy_resolution",
                status="fail",
                code=code,
                message=message,
            ),
        )
        return self._build_record(
            request,
            policy,
            list(outcomes),
            decision="deny",
            reason_code=code,
            alternatives=(),
            selected_action=None,
            uncertainty=request.uncertainty or UncertaintyInfo(known=False),
            downstream_transition=None,
            supplemental_rationale=None,
        )

    def _build_record(
        self,
        request: PolicyEvaluationInput,
        policy: LayeredPolicy | None,
        outcomes: list[RuleOutcomeRecord],
        *,
        decision: PolicyOutcome,
        reason_code: str,
        alternatives: tuple[ActionAlternative, ...],
        selected_action: str | None,
        uncertainty: UncertaintyInfo,
        downstream_transition: str | None,
        supplemental_rationale: str | None,
    ) -> PolicyDecisionRecord:
        config_hash = (
            policy.config_hash
            if policy is not None
            else canonical_hash(
                {"policy_id": request.policy_id, "policy_version": request.policy_version}
            )
        )
        record = PolicyDecisionRecord(
            decision_id=_deterministic_decision_id(request, policy),
            run_id=request.run_id,
            task_id=request.task_id,
            policy_id=policy.policy_id if policy is not None else request.policy_id,
            policy_version=policy.version if policy is not None else request.policy_version,
            layer_versions=policy.layer_versions if policy is not None else {},
            config_hash=config_hash,
            input_context_refs=request.context_refs,
            evidence_refs=request.evidence,
            input_hash=request.input_hash,
            requested_actions=request.requested_actions,
            rule_outcomes=tuple(outcomes),
            alternatives=alternatives,
            selected_action=selected_action,
            uncertainty=uncertainty,
            decision=decision,
            reason_code=reason_code,
            downstream_transition=downstream_transition,
            supplemental_rationale=supplemental_rationale,
        )
        return with_explanation(record)


__all__ = ["LayeredPolicyEvaluator"]
