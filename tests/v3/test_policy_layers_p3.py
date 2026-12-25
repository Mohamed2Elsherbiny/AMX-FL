"""P3 layered-policy, explanation, adaptation, and provenance tests.

Deterministic mock inputs only; no providers, network, or model calls.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from amxfl.coordination import Budget, PermittedScope, TaskContract
from amxfl.core.contracts import EvidenceItem, Provenance
from amxfl.policies import (
    ActionAlternative,
    AdaptiveCandidate,
    AdaptivePolicy,
    ContextCondition,
    ContextualPolicy,
    EvidenceReference,
    LayeredPolicy,
    LayeredPolicyEvaluator,
    PolicyCandidate,
    PolicyContextRef,
    PolicyDecisionRecord,
    PolicyDecisionService,
    PolicyError,
    PolicyEvaluationInput,
    PolicyPromotionError,
    PolicyRegistry,
    PolicyRegistryError,
    RuleOutcomeRecord,
    StaticPolicy,
    UncertaintyInfo,
    compute_candidate_hash,
    derive_explanation,
    evidence_content_hash,
    explanation_hash,
    policy_decision_journal_draft,
    policy_input_from_context,
    verify_explanation,
    verify_policy_decision_record,
    version_key,
    with_explanation,
)
from amxfl.runtime import InMemoryJournal
from amxfl.state import (
    InMemoryContentStore,
    InMemorySnapshotStore,
    StateContextAssembler,
    StateManager,
    StateProposal,
)

AT = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

POLICY_ID = "pedagogy"
DEFAULT_ACTIONS = ("hint", "reflect", "escalate")


def _static(**overrides: Any) -> StaticPolicy:
    data: dict[str, Any] = {
        "policy_id": POLICY_ID,
        "version": "1.0.0",
        "allowed_actions": DEFAULT_ACTIONS,
        "forbidden_actions": ("reveal_answer",),
        "forbidden_scopes": ("learner_private",),
    }
    data.update(overrides)
    return StaticPolicy(**data)


def _contextual(**overrides: Any) -> ContextualPolicy:
    data: dict[str, Any] = {"policy_id": POLICY_ID, "version": "1.0.0"}
    data.update(overrides)
    return ContextualPolicy(**data)


def _adaptive(**overrides: Any) -> AdaptivePolicy:
    data: dict[str, Any] = {
        "policy_id": POLICY_ID,
        "version": "1.0.0",
        "candidates": (
            AdaptiveCandidate(action="hint", utility=0.8),
            AdaptiveCandidate(action="reflect", utility=0.5),
        ),
        "uncertainty_threshold": 0.4,
    }
    data.update(overrides)
    return AdaptivePolicy(**data)


def _policy(
    *,
    version: str = "1.0.0",
    static: StaticPolicy | None = None,
    contextual: ContextualPolicy | None = None,
    adaptive: AdaptivePolicy | None = None,
    policy_id: str = POLICY_ID,
) -> LayeredPolicy:
    return LayeredPolicy(
        policy_id=policy_id,
        version=version,
        static=static or _static(),
        contextual=contextual or _contextual(),
        adaptive=adaptive or _adaptive(),
    )


def _request(**overrides: Any) -> PolicyEvaluationInput:
    data: dict[str, Any] = {
        "run_id": "run_p3",
        "task_id": "task_p3",
        "policy_id": POLICY_ID,
        "policy_version": "1.0.0",
        "context_refs": (PolicyContextRef(scope="session", scope_id="s1", revision=3),),
        "evidence": (EvidenceReference(evidence_id="ev-1", content_hash="hash-1"),),
        "context": {"session": {"misconception_count": 1}},
        "requested_actions": ("hint", "reflect"),
        "requested_scopes": ("session",),
        "uncertainty": UncertaintyInfo(known=True, value=0.1),
    }
    data.update(overrides)
    return PolicyEvaluationInput(**data)


def _evaluate(
    *,
    policy: LayeredPolicy | None = None,
    registry: PolicyRegistry | None = None,
    **request_overrides: Any,
) -> PolicyDecisionRecord:
    evaluator = LayeredPolicyEvaluator(registry)
    request = _request(**request_overrides)
    if policy is not None:
        return evaluator.evaluate(request, policy=policy)
    return evaluator.evaluate(request)


# ---------------------------------------------------------------------------
# Static layer: non-negotiable and fail-closed
# ---------------------------------------------------------------------------


def test_static_denial_is_not_overridden_by_contextual_or_adaptive() -> None:
    static = _static(forbidden_actions=("reveal_answer",))
    contextual = _contextual(
        conditions=(
            ContextCondition(
                condition_id="allow_if_high",
                field="session.misconception_count",
                operator="gte",
                value=0,
                effect="none",
            ),
        )
    )
    adaptive = _adaptive(
        candidates=(
            AdaptiveCandidate(action="reveal_answer", utility=1.0),
            AdaptiveCandidate(action="hint", utility=0.1),
        )
    )
    record = _evaluate(
        policy=_policy(static=static, contextual=contextual, adaptive=adaptive),
        requested_actions=("reveal_answer", "hint"),
    )
    assert record.decision == "deny"
    assert record.reason_code == "action_forbidden"
    assert record.selected_action is None
    assert record.alternatives == ()
    # Higher layers were recorded as skipped and never allowed to override.
    skips = [o for o in record.rule_outcomes if o.status == "skip"]
    assert {o.layer for o in skips} == {"contextual", "adaptive"}
    assert all(o.code == "static_denied" for o in skips)
    assert verify_explanation(record)


def test_static_permission_ceiling_and_forbidden_scopes_fail_closed() -> None:
    policy = _policy()
    ceiling = _evaluate(policy=policy, requested_actions=("hint", "unknown_action"))
    assert ceiling.decision == "deny"
    assert ceiling.reason_code == "action_not_permitted"
    assert ceiling.selected_action is None

    scopes = _evaluate(
        policy=policy,
        requested_actions=("hint",),
        requested_scopes=("session", "learner_private"),
    )
    assert scopes.decision == "deny"
    assert scopes.reason_code == "scope_forbidden"
    assert scopes.selected_action is None


def test_static_evidence_remains_required_under_contextual_and_adaptive() -> None:
    policy = _policy(static=_static(require_evidence=True))
    record = _evaluate(policy=policy, evidence=())
    assert record.decision == "deny"
    assert record.reason_code == "evidence_missing"
    assert record.selected_action is None


def test_static_answer_leakage_check_fails_closed_when_field_missing() -> None:
    policy = _policy(static=_static(forbid_answer_leakage=True))
    leaked = _evaluate(
        policy=policy,
        context={"contains_ground_truth": True},
    )
    assert leaked.decision == "deny"
    assert leaked.reason_code == "answer_leakage"

    clean = _evaluate(policy=policy, context={"contains_ground_truth": False})
    assert clean.decision == "allow"
    assert clean.selected_action == "hint"

    missing = _evaluate(policy=policy, context={})
    assert missing.decision == "deny"
    assert missing.reason_code == "answer_leakage_unknown"


def test_static_required_context_fields_deny_when_missing() -> None:
    policy = _policy(static=_static(required_context_fields=("session.objective",)))
    missing = _evaluate(policy=policy, context={})
    assert missing.decision == "deny"
    assert missing.reason_code == "static_context_missing"

    present = _evaluate(policy=policy, context={"session": {"objective": "fractions"}})
    assert present.decision == "allow"


# ---------------------------------------------------------------------------
# Contextual layer: deterministic conditions, hold/escalate/deny
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("effect", "expected_decision", "expected_reason"),
    [
        ("deny", "deny", "contextual_deny"),
        ("hold", "hold", "contextual_hold"),
        ("escalate", "escalate", "contextual_escalate"),
    ],
)
def test_contextual_condition_true_applies_declared_effect(
    effect: str, expected_decision: str, expected_reason: str
) -> None:
    policy = _policy(
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="repeat_misconception",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect=effect,  # type: ignore[arg-type]
                    reason="Repeated misconception requires layered handling",
                ),
            )
        )
    )
    record = _evaluate(policy=policy, context={"session": {"misconception_count": 4}})
    assert record.decision == expected_decision
    assert record.reason_code == expected_reason
    assert record.selected_action is None
    # Adaptive layer was skipped because contextual was terminal.
    adaptive_outcomes = [o for o in record.rule_outcomes if o.layer == "adaptive"]
    assert len(adaptive_outcomes) == 1
    assert adaptive_outcomes[0].status == "skip"
    assert adaptive_outcomes[0].code == "contextual_terminal"
    assert verify_explanation(record)


def test_contextual_condition_false_allows_adaptive_selection() -> None:
    policy = _policy(
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="repeat_misconception",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                ),
            )
        )
    )
    record = _evaluate(policy=policy, context={"session": {"misconception_count": 1}})
    assert record.decision == "allow"
    assert record.reason_code == "adaptive_selected"
    assert record.selected_action == "hint"
    condition = next(o for o in record.rule_outcomes if o.rule_id == "repeat_misconception")
    assert condition.code == "condition_false"


def test_contextual_missing_required_input_holds_and_optional_input_skips() -> None:
    required_policy = _policy(
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="requires_x",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                    required=True,
                ),
            )
        )
    )
    held = _evaluate(policy=required_policy, context={})
    assert held.decision == "hold"
    assert held.reason_code == "contextual_input_missing"
    assert verify_explanation(held)

    optional_policy = _policy(
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="optional_x",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                    required=False,
                ),
            )
        )
    )
    allowed = _evaluate(policy=optional_policy, context={})
    assert allowed.decision == "allow"
    assert allowed.selected_action == "hint"
    optional = next(o for o in allowed.rule_outcomes if o.rule_id == "optional_x")
    assert optional.status == "skip"
    assert optional.code == "contextual_input_absent"


def test_contextual_type_error_fails_closed_to_hold() -> None:
    policy = _policy(
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="numeric_check",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                ),
            )
        )
    )
    record = _evaluate(policy=policy, context={"session": {"misconception_count": "many"}})
    assert record.decision == "hold"
    assert record.reason_code == "contextual_evaluation_error"
    assert verify_explanation(record)


def test_contextual_restriction_narrows_actions_and_blocks_adaptive_widening() -> None:
    policy = _policy(
        contextual=_contextual(restrict_actions=("hint",)),
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="hint", utility=0.8),
                AdaptiveCandidate(action="reflect", utility=0.9),
            )
        ),
    )
    # A request for a restricted action is denied by the contextual layer.
    denied = _evaluate(policy=policy, requested_actions=("hint", "reflect"))
    assert denied.decision == "deny"
    assert denied.reason_code == "action_restricted"

    # Even when adaptive ranks 'reflect' higher, it cannot select outside the
    # contextual restriction and the restricted action cannot be requested.
    allowed = _evaluate(policy=policy, requested_actions=("hint",))
    assert allowed.decision == "allow"
    assert allowed.selected_action == "hint"
    reflect = next(a for a in allowed.alternatives if a.action == "reflect")
    assert reflect.status == "rejected"
    assert reflect.reason == "action_not_requested"


# ---------------------------------------------------------------------------
# Adaptive layer: select only among already-permitted, evidence-supported actions
# ---------------------------------------------------------------------------


def test_adaptive_selects_highest_utility_and_records_alternatives() -> None:
    policy = _policy(
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="reflect", utility=0.4),
                AdaptiveCandidate(action="hint", utility=0.9),
            )
        )
    )
    record = _evaluate(policy=policy, requested_actions=("hint", "reflect"))
    assert record.decision == "allow"
    assert record.reason_code == "adaptive_selected"
    assert record.selected_action == "hint"
    selected = [a for a in record.alternatives if a.status == "selected"]
    assert [(a.action, a.reason) for a in selected] == [("hint", "highest_utility")]
    rejected = {a.action: a.reason for a in record.alternatives if a.status == "rejected"}
    assert rejected["reflect"] == "lower_utility"
    assert verify_explanation(record)


def test_adaptive_tie_break_is_declared_and_deterministic() -> None:
    by_name = _policy(
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="reflect", utility=0.7),
                AdaptiveCandidate(action="hint", utility=0.7),
            ),
            tie_break="action_name",
        )
    )
    assert _evaluate(policy=by_name).selected_action == "hint"

    by_order = _policy(
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="reflect", utility=0.7),
                AdaptiveCandidate(action="hint", utility=0.7),
            ),
            tie_break="declared_order",
        )
    )
    order_record = _evaluate(policy=by_order)
    assert order_record.selected_action == "reflect"
    loser = next(a for a in order_record.alternatives if a.action == "hint")
    assert loser.reason == "tie_break"


def test_adaptive_cannot_invent_or_select_unrequested_action() -> None:
    invented = _policy(
        adaptive=_adaptive(
            candidates=(AdaptiveCandidate(action="magic_escalation", utility=1.0),)
        )
    )
    record = _evaluate(policy=invented, requested_actions=("hint",))
    assert record.decision == "hold"
    assert record.reason_code == "no_permitted_candidate"
    assert record.selected_action is None
    assert record.alternatives[0].action == "magic_escalation"
    assert record.alternatives[0].status == "rejected"
    assert record.alternatives[0].reason == "action_not_requested"
    assert verify_explanation(record)


def test_adaptive_requires_declared_evidence() -> None:
    policy = _policy(
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="hint", utility=0.9, required_evidence=("ev-2",)),
                AdaptiveCandidate(action="reflect", utility=0.4),
            )
        )
    )
    record = _evaluate(policy=policy)
    assert record.decision == "allow"
    assert record.selected_action == "reflect"
    hint = next(a for a in record.alternatives if a.action == "hint")
    assert hint.status == "rejected"
    assert hint.reason == "required_evidence_missing"

    # When no eligible candidate remains the decision holds rather than guessing.
    only_hint = _policy(
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="hint", utility=0.9, required_evidence=("ev-2",)),
            )
        )
    )
    held = _evaluate(policy=only_hint)
    assert held.decision == "hold"
    assert held.reason_code == "no_permitted_candidate"


def test_adaptive_missing_or_unknown_uncertainty_fails_closed() -> None:
    policy = _policy()
    absent = _evaluate(policy=policy, uncertainty=None)
    assert absent.decision == "hold"
    assert absent.reason_code == "uncertainty_unknown"
    assert absent.uncertainty.known is False
    assert verify_explanation(absent)

    explicit_unknown = _evaluate(
        policy=policy, uncertainty=UncertaintyInfo(known=False)
    )
    assert explicit_unknown.decision == "hold"
    assert explicit_unknown.reason_code == "uncertainty_unknown"


def test_adaptive_uncertainty_above_threshold_holds_and_at_threshold_allows() -> None:
    policy = _policy(adaptive=_adaptive(uncertainty_threshold=0.4))
    too_high = _evaluate(
        policy=policy, uncertainty=UncertaintyInfo(known=True, value=0.41)
    )
    assert too_high.decision == "hold"
    assert too_high.reason_code == "uncertainty_exceeds_threshold"

    boundary = _evaluate(
        policy=policy, uncertainty=UncertaintyInfo(known=True, value=0.4)
    )
    assert boundary.decision == "allow"
    assert boundary.selected_action == "hint"


def test_adaptive_min_confidence_is_enforced_fail_closed() -> None:
    policy = _policy(
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(action="hint", utility=0.9, min_confidence=0.8),
                AdaptiveCandidate(action="reflect", utility=0.4),
            )
        )
    )
    unavailable = _evaluate(policy=policy, confidence=None)
    assert unavailable.decision == "allow"
    assert unavailable.selected_action == "reflect"
    assert (
        next(a for a in unavailable.alternatives if a.action == "hint").reason
        == "confidence_unavailable"
    )

    below = _evaluate(policy=policy, confidence=0.5)
    assert below.selected_action == "reflect"
    assert (
        next(a for a in below.alternatives if a.action == "hint").reason
        == "confidence_below_minimum"
    )

    eligible = _evaluate(policy=policy, confidence=0.9)
    assert eligible.selected_action == "hint"


def test_adaptive_disabled_preserves_static_and_contextual_gates() -> None:
    policy = _policy(adaptive=_adaptive(enabled=False))
    record = _evaluate(policy=policy)
    assert record.decision == "allow"
    assert record.reason_code == "allowed"
    assert record.selected_action is None
    disabled = next(o for o in record.rule_outcomes if o.layer == "adaptive")
    assert disabled.status == "skip"
    assert disabled.code == "adaptive_disabled"

    # Static still wins even when adaptive is disabled.
    denied = _evaluate(policy=policy, requested_actions=("reveal_answer",))
    assert denied.decision == "deny"
    assert denied.reason_code == "action_forbidden"


def test_adaptive_required_context_fields_hold_when_missing() -> None:
    policy = _policy(
        adaptive=_adaptive(required_context_fields=("session.evidence_summary",))
    )
    held = _evaluate(policy=policy, context={})
    assert held.decision == "hold"
    assert held.reason_code == "adaptive_input_missing"
    assert verify_explanation(held)


# ---------------------------------------------------------------------------
# Version resolution fail-closed behavior
# ---------------------------------------------------------------------------


def test_missing_and_unknown_policy_versions_fail_closed() -> None:
    policy = _policy()
    registry = PolicyRegistry([policy])

    missing = _evaluate(
        registry=registry, policy_version=None
    )
    assert missing.decision == "deny"
    assert missing.reason_code == "policy_version_missing"
    assert verify_explanation(missing)

    unknown = _evaluate(
        registry=registry, policy_version="9.9.9"
    )
    assert unknown.decision == "deny"
    assert unknown.reason_code == "policy_version_unknown"
    assert verify_explanation(unknown)

    mismatch = LayeredPolicyEvaluator(registry).evaluate(
        _request(policy_version="9.9.9"), policy=policy
    )
    assert mismatch.decision == "deny"
    assert mismatch.reason_code == "policy_version_mismatch"

    # A missing version fails closed even when a policy object is supplied directly.
    explicit_missing = LayeredPolicyEvaluator().evaluate(
        _request(policy_version=None), policy=policy
    )
    assert explicit_missing.decision == "deny"
    assert explicit_missing.reason_code == "policy_version_missing"


def test_uncertainty_model_rejects_inconsistent_known_value() -> None:
    with pytest.raises(ValidationError):
        UncertaintyInfo(known=True, value=None)
    with pytest.raises(ValidationError):
        UncertaintyInfo(known=False, value=0.2)


# ---------------------------------------------------------------------------
# Explanation reproducibility and determinism
# ---------------------------------------------------------------------------


def test_explanation_is_reproducible_from_record_alone_and_tamper_evident() -> None:
    policy = _policy(
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="repeat_misconception",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                ),
            )
        )
    )
    record = _evaluate(policy=policy, context={"session": {"misconception_count": 4}})
    assert verify_explanation(record)
    assert record.explanation_hash == explanation_hash(record.explanation)

    stripped = record.model_copy(update={"explanation": "", "explanation_hash": ""})
    assert derive_explanation(stripped) == record.explanation
    assert with_explanation(stripped) == record

    tampered_text = record.model_copy(update={"explanation": "trust me"})
    assert not verify_explanation(tampered_text)

    tampered_record = record.model_copy(update={"decision": "allow", "reason_code": "x"})
    assert not verify_explanation(tampered_record)

    missing = record.model_copy(update={"explanation": "", "explanation_hash": ""})
    assert not verify_explanation(missing)


def test_model_rationale_is_supplemental_and_never_changes_explanation() -> None:
    policy = _policy()
    evaluator = LayeredPolicyEvaluator()
    plain = evaluator.evaluate(_request(), policy=policy)
    with_rationale = evaluator.evaluate(
        _request(),
        policy=policy,
        supplemental_rationale="An LLM suggests escalating to a human teacher.",
    )
    assert with_rationale.explanation == plain.explanation
    assert with_rationale.explanation_hash == plain.explanation_hash
    assert with_rationale.supplemental_rationale is not None
    assert "LLM suggests" not in with_rationale.explanation
    assert verify_explanation(with_rationale)


def test_evaluation_is_deterministic_and_seed_scoped() -> None:
    policy = _policy()
    evaluator = LayeredPolicyEvaluator()
    first = evaluator.evaluate(_request(), policy=policy)
    second = evaluator.evaluate(_request(), policy=policy)
    assert first.model_dump() == second.model_dump()
    assert first.fingerprint() == second.fingerprint()

    seeded = evaluator.evaluate(_request(seed=7), policy=policy)
    assert seeded.input_hash != first.input_hash
    assert seeded.decision_id != first.decision_id
    assert seeded.selected_action == first.selected_action

    # Fingerprints exclude generated identifiers and explanation text.
    renamed = first.model_copy(update={"decision_id": "different_id"})
    assert renamed.fingerprint() == first.fingerprint()
    changed = first.model_copy(update={"selected_action": "reflect"})
    assert changed.fingerprint() != first.fingerprint()


def test_downstream_transition_is_part_of_reproducible_explanation() -> None:
    policy = _policy()
    record = LayeredPolicyEvaluator().evaluate(
        _request(), policy=policy, downstream_transition="dispatch_hint_step"
    )
    assert "Downstream transition: dispatch_hint_step." in record.explanation
    assert verify_explanation(record)
    tampered = record.model_copy(update={"downstream_transition": "other_step"})
    assert not verify_explanation(tampered)


# ---------------------------------------------------------------------------
# Registry: immutable versions, promotion, rollback
# ---------------------------------------------------------------------------


def _candidate(
    *,
    target_version: str = "1.1.0",
    base: LayeredPolicy | None = None,
    recommendation: str = "promote",
    approval_metrics: dict[str, float] | None = None,
) -> PolicyCandidate:
    base = base or _policy()
    return PolicyCandidate.create(
        candidate_id="cand_1",
        policy_id=base.policy_id,
        target_version=target_version,
        static=base.static,
        contextual=base.contextual,
        adaptive=base.adaptive,
        report_id="report_1",
        metrics=approval_metrics or {"accuracy": 0.92, "hold_rate": 0.04},
        recommendation=recommendation,  # type: ignore[arg-type]
        notes="shadow evaluation on deterministic suite",
        diff={"adaptive.uncertainty_threshold": {"from": 0.4, "to": 0.35}},
    )


def test_policy_models_are_immutable_and_versioned() -> None:
    policy = _policy()
    with pytest.raises(ValidationError):
        policy.version = "2.0.0"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        policy.static.allowed_actions = ("anything",)  # type: ignore[misc]

    layered = _policy(version="1.2.0")
    assert layered.layer_versions == {
        "static": "1.0.0",
        "contextual": "1.0.0",
        "adaptive": "1.0.0",
    }
    assert layered.config_hash != _policy(version="1.1.0").config_hash
    assert version_key("1.10.0") > version_key("1.9.0")


def test_registry_rejects_duplicate_and_unknown_versions() -> None:
    registry = PolicyRegistry([_policy()])
    with pytest.raises(PolicyRegistryError):
        registry.register(_policy())
    with pytest.raises(PolicyRegistryError):
        registry.get(POLICY_ID, "9.9.9")
    with pytest.raises(PolicyRegistryError):
        registry.get("unknown_policy")
    assert registry.versions(POLICY_ID) == ("1.0.0",)
    assert registry.active_version(POLICY_ID) == "1.0.0"


def test_registry_promotes_candidate_and_rolls_back_to_prior_version() -> None:
    registry = PolicyRegistry([_policy()])
    candidate = _candidate()
    promoted = registry.promote(candidate, approval_id="approval-1", approved_by="owner")
    assert promoted.version == "1.1.0"
    assert registry.active_version(POLICY_ID) == "1.1.0"
    assert registry.versions(POLICY_ID) == ("1.0.0", "1.1.0")

    history = registry.history(POLICY_ID)
    assert [entry.operation for entry in history] == ["promote"]
    assert history[0].from_version == "1.0.0"
    assert history[0].to_version == "1.1.0"
    assert history[0].approval_id == "approval-1"
    assert history[0].candidate_hash == candidate.artifact_hash
    assert history[0].evaluation_report_hash is not None

    # Evaluator resolves the promoted version when explicitly requested.
    new_record = LayeredPolicyEvaluator(registry).evaluate(
        _request(policy_version="1.1.0")
    )
    assert new_record.policy_version == "1.1.0"
    assert new_record.decision == "allow"
    assert new_record.config_hash == promoted.config_hash
    assert verify_explanation(new_record)

    # Rollback explicitly selects the prior approved immutable version.
    rolled_back = registry.rollback(
        POLICY_ID, "1.0.0", approval_id="approval-2", approved_by="owner"
    )
    assert rolled_back.version == "1.0.0"
    assert registry.active_version(POLICY_ID) == "1.0.0"
    assert [entry.operation for entry in registry.history(POLICY_ID)] == [
        "promote",
        "rollback",
    ]
    assert registry.history(POLICY_ID)[-1].from_version == "1.1.0"
    assert registry.history(POLICY_ID)[-1].to_version == "1.0.0"

    # Rollback cannot move forward; history remains intact.
    with pytest.raises(PolicyPromotionError):
        registry.rollback(POLICY_ID, "1.1.0", approval_id="approval-3", approved_by="owner")


def test_promotion_requires_reviewed_candidate_and_explicit_approval() -> None:
    registry = PolicyRegistry([_policy()])

    rejected_candidate = _candidate(recommendation="reject")
    with pytest.raises(PolicyPromotionError):
        registry.promote(
            rejected_candidate, approval_id="approval-1", approved_by="owner"
        )
    assert registry.active_version(POLICY_ID) == "1.0.0"

    with pytest.raises(PolicyPromotionError):
        registry.promote(_candidate(), approval_id=" ", approved_by="owner")
    with pytest.raises(PolicyPromotionError):
        registry.promote(_candidate(), approval_id="approval-1", approved_by="")
    assert registry.versions(POLICY_ID) == ("1.0.0",)

    # Target version must be strictly newer than the active version.
    with pytest.raises(PolicyPromotionError):
        registry.promote(
            _candidate(target_version="0.9.0"),
            approval_id="approval-1",
            approved_by="owner",
        )
    with pytest.raises(PolicyPromotionError):
        registry.promote(
            _candidate(target_version="1.0.0"),
            approval_id="approval-1",
            approved_by="owner",
        )


def test_candidate_report_hash_is_bound_to_artifact() -> None:
    candidate = _candidate()
    assert candidate.evaluation_report.candidate_hash == candidate.artifact_hash == (
        compute_candidate_hash(
            policy_id=candidate.policy_id,
            target_version=candidate.target_version,
            static=candidate.static,
            contextual=candidate.contextual,
            adaptive=candidate.adaptive,
        )
    )
    tampered_report = candidate.evaluation_report.model_copy(
        update={"candidate_hash": "0" * 64}
    )
    with pytest.raises(ValidationError):
        PolicyCandidate(
            candidate_id=candidate.candidate_id,
            policy_id=candidate.policy_id,
            target_version=candidate.target_version,
            static=candidate.static,
            contextual=candidate.contextual,
            adaptive=candidate.adaptive,
            evaluation_report=tampered_report,
            diff=candidate.diff,
        )


# ---------------------------------------------------------------------------
# Content-minimized journaling / replay provenance
# ---------------------------------------------------------------------------


async def test_decision_record_journals_minimal_metadata_and_replays() -> None:
    policy = _policy()
    evaluator = LayeredPolicyEvaluator(PolicyRegistry([policy]))
    record = evaluator.evaluate(
        _request(
            context={
                "session": {
                    "misconception_count": 1,
                    "private_note": "sensitive learner detail",
                }
            },
            evidence=(
                EvidenceReference(
                    evidence_id="ev-1",
                    content_hash="hash-1",
                    source="retrieval",
                ),
            ),
        ),
        policy=policy,
    )
    draft = policy_decision_journal_draft(record, causation_id="task_p3")
    assert draft.run_id == "run_p3"
    assert draft.task_id == "task_p3"
    assert draft.payload_hash == record.fingerprint()
    serialized_details = str(draft.details)
    assert "sensitive learner detail" not in serialized_details
    assert "hash-1" not in serialized_details
    assert draft.details["decision"] == "allow"
    assert draft.details["policy_version"] == "1.0.0"
    assert draft.details["explanation_hash"] == record.explanation_hash

    journal = InMemoryJournal()
    event = await journal.append(draft)
    assert event.seq == 1
    assert await journal.verify_chain("run_p3")

    replayed = evaluator.evaluate(
        _request(
            context={
                "session": {
                    "misconception_count": 1,
                    "private_note": "sensitive learner detail",
                }
            },
            evidence=(
                EvidenceReference(
                    evidence_id="ev-1",
                    content_hash="hash-1",
                    source="retrieval",
                ),
            ),
        ),
        policy=policy,
    )
    assert replayed.fingerprint() == record.fingerprint()
    assert replayed.model_dump() == record.model_dump()
    assert verify_explanation(replayed)


def test_policy_error_hierarchy_and_exported_types() -> None:
    assert issubclass(PolicyRegistryError, PolicyError)
    assert issubclass(PolicyPromotionError, PolicyError)
    assert isinstance(_policy(), LayeredPolicy)
    assert isinstance(_request(), PolicyEvaluationInput)
    assert isinstance(_evaluate(policy=_policy()), PolicyDecisionRecord)
    assert RuleOutcomeRecord.__name__ == "RuleOutcomeRecord"
    assert ActionAlternative.__name__ == "ActionAlternative"


async def test_decision_service_journals_and_verifies_before_returning() -> None:
    policy = _policy()
    journal = InMemoryJournal()
    service = PolicyDecisionService(LayeredPolicyEvaluator(PolicyRegistry([policy])), journal)
    record = await service.evaluate_and_journal(
        _request(policy_version="1.0.0"),
        downstream_transition="dispatch_hint",
        causation_id="task_p3",
    )
    assert record.decision == "allow"
    assert record.selected_action == "hint"
    assert record.downstream_transition == "dispatch_hint"
    assert verify_policy_decision_record(record)
    assert not verify_policy_decision_record(record, expected_fingerprint="0" * 64)

    events = await journal.events("run_p3")
    assert len(events) == 1
    event = events[0]
    assert event.event_type.value == "policy_decision"
    assert event.payload_hash == record.fingerprint()
    assert verify_policy_decision_record(record, expected_fingerprint=event.payload_hash)
    assert await journal.verify_chain("run_p3")


# ---------------------------------------------------------------------------
# Bridge from P2 scoped context + evidence provenance
# ---------------------------------------------------------------------------


async def test_policy_input_bridge_uses_scoped_context_revisions_and_evidence_provenance() -> None:
    manager = StateManager(
        snapshots=InMemorySnapshotStore(),
        journal=InMemoryJournal(),
        content_store=InMemoryContentStore(),
    )
    await manager.apply(
        StateProposal(
            proposal_id="seed_policy_ctx",
            run_id="run_bridge",
            task_id="task_bridge",
            scope="session",
            scope_id="s1",
            expected_revision=0,
            changes={
                "misconception_count": 1,
                "private_note": "do not expose",
            },
            provenance=Provenance(
                kind="observed", source="test", method="seed", at=AT
            ),
            actor="seed",
        )
    )
    task = TaskContract(
        task_id="task_bridge",
        workflow_run_id="run_bridge",
        step_id="step_bridge",
        capability="draft",
        capability_version="1.0.0",
        input_contract="text.in.v1",
        output_contract="text.out.v1",
        structured_input={"text": "hello"},
        budget=Budget(
            deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=2
        ),
        permitted_scope=PermittedScope(state_scopes=("session",), actions=("hint",)),
        trace_id="trace_bridge",
    )
    context = await StateContextAssembler().assemble(
        run_id="run_bridge",
        task=task,
        reader=manager,
        scope_ids={"session": "s1"},
        required_scopes=("session",),
        redact_fields={"session": ("private_note",)},
    )
    evidence = EvidenceItem(
        evidence_id="ev-1",
        content="worked fraction example",
        source_id="doc-fractions",
        source_type="textbook",
        relevance_score=0.9,
        metadata={"page": 4},
        retrieved_at=AT,
    )
    request = policy_input_from_context(
        run_id="run_bridge",
        task_id="task_bridge",
        policy_id=POLICY_ID,
        policy_version="1.0.0",
        context=context,
        evidence=(evidence,),
        requested_actions=("hint", "reflect"),
        uncertainty=UncertaintyInfo(known=True, value=0.1),
    )
    assert request.context == {"session": {"misconception_count": 1}}
    assert request.context_refs == (
        PolicyContextRef(scope="session", scope_id="s1", revision=1),
    )
    assert request.evidence == (
        EvidenceReference(
            evidence_id="ev-1",
            content_hash=evidence_content_hash(evidence),
            source="doc-fractions",
        ),
    )
    # Retrieved timestamp is excluded from the content hash.
    same_content = evidence.model_copy(update={"retrieved_at": AT.replace(hour=13)})
    assert evidence_content_hash(same_content) == evidence_content_hash(evidence)
    changed_content = evidence.model_copy(update={"content": "different"})
    assert evidence_content_hash(changed_content) != evidence_content_hash(evidence)

    policy = _policy(
        static=_static(
            required_context_fields=("session.misconception_count",)
        ),
        contextual=_contextual(
            conditions=(
                ContextCondition(
                    condition_id="repeat_misconception",
                    field="session.misconception_count",
                    operator="gte",
                    value=3,
                    effect="escalate",
                ),
            )
        ),
        adaptive=_adaptive(
            candidates=(
                AdaptiveCandidate(
                    action="hint", utility=0.8, required_evidence=("ev-1",)
                ),
                AdaptiveCandidate(action="reflect", utility=0.5),
            )
        ),
    )
    record = LayeredPolicyEvaluator(PolicyRegistry([policy])).evaluate(request)
    assert record.decision == "allow"
    assert record.selected_action == "hint"
    assert record.input_context_refs == request.context_refs
    assert record.evidence_refs == request.evidence
    assert record.uncertainty.known is True
    assert verify_explanation(record)
    assert "do not expose" not in record.explanation
    assert "private_note" not in record.explanation
