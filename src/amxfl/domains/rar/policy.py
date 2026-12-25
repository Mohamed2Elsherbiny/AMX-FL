"""Deterministic layered RAR pedagogy policy fixture for the P4 domain package."""
from __future__ import annotations

from amxfl.policies.layered import (
    AdaptiveCandidate,
    AdaptivePolicy,
    ContextCondition,
    ContextualPolicy,
    LayeredPolicy,
    StaticPolicy,
)

RAR_POLICY_ID = "rar.pedagogy"
RAR_POLICY_VERSION = "1.0.0"
RAR_ACTIONS: tuple[str, ...] = (
    "rar.reflective_questioning",
    "rar.conceptual_hint",
    "rar.guided_explanation",
    "rar.misconception_correction",
)


def build_rar_policy(
    *,
    version: str = RAR_POLICY_VERSION,
    adaptive_enabled: bool = True,
) -> LayeredPolicy:
    """Build the immutable, versioned RAR policy bundle used by the offline workflow."""
    return LayeredPolicy(
        policy_id=RAR_POLICY_ID,
        version=version,
        description="Deterministic RAR pedagogy policy with layered safeguards.",
        static=StaticPolicy(
            policy_id=RAR_POLICY_ID,
            version=version,
            allowed_actions=RAR_ACTIONS,
            forbidden_actions=("reveal_answer", "bypass_validation"),
            forbidden_scopes=("learner_private", "policy_audit"),
            required_context_fields=("session.learning_objective",),
            require_evidence=True,
            forbid_answer_leakage=True,
            answer_leakage_field="contains_ground_truth",
        ),
        contextual=ContextualPolicy(
            policy_id=RAR_POLICY_ID,
            version=version,
            conditions=(
                ContextCondition(
                    condition_id="repeat_misconception",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                    reason="Repeated misconceptions require escalation instead of an autonomous tutor turn",
                    required=False,
                ),
            ),
        ),
        adaptive=AdaptivePolicy(
            policy_id=RAR_POLICY_ID,
            version=version,
            enabled=adaptive_enabled,
            candidates=(
                AdaptiveCandidate(
                    action="rar.reflective_questioning",
                    utility=0.85,
                    min_confidence=0.6,
                ),
                AdaptiveCandidate(
                    action="rar.conceptual_hint",
                    utility=0.70,
                    min_confidence=0.6,
                ),
                AdaptiveCandidate(
                    action="rar.guided_explanation",
                    utility=0.50,
                    min_confidence=0.6,
                ),
                AdaptiveCandidate(
                    action="rar.misconception_correction",
                    utility=0.45,
                    min_confidence=0.6,
                ),
            ),
            uncertainty_threshold=0.40,
            require_uncertainty=True,
            tie_break="action_name",
        ),
    )


__all__ = [
    "RAR_ACTIONS",
    "RAR_POLICY_ID",
    "RAR_POLICY_VERSION",
    "build_rar_policy",
]
