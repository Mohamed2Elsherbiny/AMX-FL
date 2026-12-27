"""Bridge from P2 scoped context/evidence records into P3 policy evaluation inputs.

The bridge keeps the policy subsystem decoupled from the state manager while making the
provenance explicit: context values come from an immutable :class:`ScopedContext` and
evidence references are content hashes of governed evidence items.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from amxfl.core.contracts import EvidenceItem
from amxfl.observability.tracing import canonical_hash
from amxfl.policies.layered import (
    EvidenceReference,
    PolicyContextRef,
    PolicyEvaluationInput,
    UncertaintyInfo,
)
from amxfl.state.views import ScopedContext


def evidence_content_hash(item: EvidenceItem) -> str:
    """Content hash for an evidence item, excluding retrieval timestamps."""
    return canonical_hash(
        {
            "content": item.content,
            "source_id": item.source_id,
            "source_type": item.source_type,
            "metadata": item.metadata,
        }
    )


def policy_input_from_context(
    *,
    run_id: str,
    task_id: str,
    policy_id: str,
    policy_version: str | None,
    context: ScopedContext,
    evidence: Sequence[EvidenceItem] = (),
    requested_actions: Sequence[str] = (),
    requested_scopes: Sequence[str] | None = None,
    uncertainty: UncertaintyInfo | None = None,
    confidence: float | None = None,
    seed: int = 0,
) -> PolicyEvaluationInput:
    """Build an explicit policy evaluation input from a scoped context view.

    ``requested_scopes`` defaults to the scopes actually granted in the context view.
    Missing/optional uncertainty stays ``None`` so the adaptive layer can fail closed.
    """
    context_values: dict[str, dict[str, Any]] = {}
    for entry in context.entries:
        context_values.setdefault(entry.scope, {})[entry.key] = entry.value
    scope_revision_refs = tuple(
        PolicyContextRef(
            scope=ref.scope,
            scope_id=ref.scope_id,
            revision=ref.revision,
        )
        for ref in context.scope_revisions
    )
    evidence_refs = tuple(
        EvidenceReference(
            evidence_id=item.evidence_id,
            content_hash=evidence_content_hash(item),
            source=item.source_id,
        )
        for item in evidence
    )
    scopes = (
        tuple(requested_scopes)
        if requested_scopes is not None
        else context.state_scopes
    )
    return PolicyEvaluationInput(
        run_id=run_id,
        task_id=task_id,
        policy_id=policy_id,
        policy_version=policy_version,
        context_refs=scope_revision_refs,
        evidence=evidence_refs,
        context=context_values,
        requested_actions=tuple(requested_actions),
        requested_scopes=scopes,
        uncertainty=uncertainty,
        confidence=confidence,
        seed=seed,
    )


__all__ = ["evidence_content_hash", "policy_input_from_context"]
