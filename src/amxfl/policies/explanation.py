"""Deterministic explanation derivation for P3 policy decision records.

The authoritative explanation is a pure function of the decision record fields other
than ``explanation`` and ``explanation_hash``. A model-generated rationale may be stored
in ``supplemental_rationale`` but is never consulted here.
"""
from __future__ import annotations

import hashlib

from amxfl.policies.layered import (
    ActionAlternative,
    PolicyDecisionRecord,
    RuleOutcomeRecord,
)

# Fields that are outputs of the explanation function, not inputs.
_EXPLANATION_FIELDS = frozenset({"explanation", "explanation_hash"})


def _explanation_inputs(record: PolicyDecisionRecord) -> PolicyDecisionRecord:
    return record.model_copy(update={"explanation": "", "explanation_hash": ""})


def _format_layer_versions(record: PolicyDecisionRecord) -> str:
    if not record.layer_versions:
        return "none"
    return ", ".join(
        f"{layer}={record.layer_versions[layer]}"
        for layer in ("static", "contextual", "adaptive")
        if layer in record.layer_versions
    )


def _format_rule_outcome(outcome: RuleOutcomeRecord) -> str:
    text = f"{outcome.layer}.{outcome.rule_id}={outcome.status}"
    if outcome.code:
        text += f"[{outcome.code}]"
    return text


def _format_alternative(alternative: ActionAlternative) -> str:
    text = f"'{alternative.action}' {alternative.status} ({alternative.reason})"
    if alternative.utility is not None:
        text += f" utility={alternative.utility:.4f}"
    return text


def _format_uncertainty(record: PolicyDecisionRecord) -> str:
    uncertainty = record.uncertainty
    if not uncertainty.known:
        return "uncertainty=unknown"
    source = f", calibration={uncertainty.calibration_source}" if uncertainty.calibration_source else ""
    assert uncertainty.value is not None
    return f"uncertainty={uncertainty.value:.4f}{source}"


def derive_explanation(record: PolicyDecisionRecord) -> str:
    """Return the canonical explanation derived only from the record.

    The output is stable for a fixed record: it uses declared tuple ordering and never
    references generated identifiers, wall-clock timestamps, or free-form rationales.
    """
    inputs = _explanation_inputs(record)
    parts: list[str] = []

    parts.append(
        f"Policy '{inputs.policy_id}' version {inputs.policy_version or 'missing'} "
        f"(layers: {_format_layer_versions(inputs)}) decided {inputs.decision} "
        f"with reason '{inputs.reason_code}'."
    )

    if inputs.rule_outcomes:
        rules = "; ".join(_format_rule_outcome(outcome) for outcome in inputs.rule_outcomes)
        parts.append(f"Rule outcomes: {rules}.")
    else:
        parts.append("No rule outcomes were recorded.")

    if inputs.selected_action is not None:
        parts.append(f"Selected action: '{inputs.selected_action}'.")
    else:
        parts.append("No action was selected.")

    if inputs.alternatives:
        alternatives = "; ".join(
            _format_alternative(alternative) for alternative in inputs.alternatives
        )
        parts.append(f"Alternatives: {alternatives}.")
    else:
        parts.append("No alternatives were recorded.")

    parts.append(_format_uncertainty(inputs) + ".")

    if inputs.evidence_refs:
        evidence = ", ".join(ref.evidence_id for ref in inputs.evidence_refs)
        parts.append(f"Evidence: {evidence}.")
    else:
        parts.append("Evidence: none.")

    if inputs.input_context_refs:
        refs = ", ".join(
            f"{ref.scope}:{ref.scope_id}@{ref.revision}"
            for ref in inputs.input_context_refs
        )
        parts.append(f"Context revisions: {refs}.")

    parts.append(f"Input hash: {inputs.input_hash}.")

    if inputs.downstream_transition is not None:
        parts.append(f"Downstream transition: {inputs.downstream_transition}.")

    return " ".join(parts)


def explanation_hash(explanation: str) -> str:
    return hashlib.sha256(explanation.encode("utf-8")).hexdigest()


def with_explanation(record: PolicyDecisionRecord) -> PolicyDecisionRecord:
    """Attach the derived explanation and its hash to a decision record."""
    explanation = derive_explanation(record)
    return record.model_copy(
        update={
            "explanation": explanation,
            "explanation_hash": explanation_hash(explanation),
        }
    )


def verify_explanation(record: PolicyDecisionRecord) -> bool:
    """Return whether the stored explanation is reproducible from the record alone."""
    if not record.explanation or not record.explanation_hash:
        return False
    expected = derive_explanation(record)
    return (
        record.explanation == expected
        and record.explanation_hash == explanation_hash(expected)
    )


__all__ = [
    "derive_explanation",
    "explanation_hash",
    "verify_explanation",
    "with_explanation",
]
