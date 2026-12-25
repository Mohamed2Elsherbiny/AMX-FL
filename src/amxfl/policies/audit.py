"""Content-minimized journal adapter for P3 policy decision records.

Decision records may reference typed context and evidence, but journal details must not
retain raw governed content. Only identifiers, versions, hashes, and the derived
explanation hash are written.
"""
from __future__ import annotations

from typing import Protocol

from amxfl.policies.evaluator import LayeredPolicyEvaluator
from amxfl.policies.explanation import verify_explanation
from amxfl.policies.layered import LayeredPolicy, PolicyDecisionRecord, PolicyEvaluationInput
from amxfl.runtime.journal import JournalEvent, JournalEventDraft, JournalEventType


class PolicyJournalPort(Protocol):
    async def append(self, draft: JournalEventDraft) -> JournalEvent:
        """Append a journal event draft and return the stored event."""
        ...


def policy_decision_journal_draft(
    record: PolicyDecisionRecord,
    *,
    actor: str = "policy_engine",
    causation_id: str | None = None,
) -> JournalEventDraft:
    """Convert a decision record into a content-minimized journal event draft."""
    return JournalEventDraft(
        run_id=record.run_id,
        event_type=JournalEventType.POLICY_DECISION,
        actor=actor,
        causation_id=causation_id,
        task_id=record.task_id,
        payload_hash=record.fingerprint(),
        details={
            "decision_id": record.decision_id,
            "policy_id": record.policy_id,
            "policy_version": record.policy_version,
            "layer_versions": dict(record.layer_versions),
            "config_hash": record.config_hash,
            "input_hash": record.input_hash,
            "decision": record.decision,
            "reason_code": record.reason_code,
            "selected_action": record.selected_action,
            "uncertainty": record.uncertainty.model_dump(mode="json"),
            "explanation_hash": record.explanation_hash,
            "context_revision_count": len(record.input_context_refs),
            "evidence_count": len(record.evidence_refs),
        },
    )


def verify_policy_decision_record(
    record: PolicyDecisionRecord,
    *,
    expected_fingerprint: str | None = None,
) -> bool:
    """Verify an explanation is reproducible and optionally matches a journaled hash."""
    if not verify_explanation(record):
        return False
    return not (
        expected_fingerprint is not None
        and record.fingerprint() != expected_fingerprint
    )


class PolicyDecisionService:
    """Evaluate a layered policy and journal its content-minimized decision record."""

    def __init__(self, evaluator: LayeredPolicyEvaluator, journal: PolicyJournalPort) -> None:
        self.evaluator = evaluator
        self.journal = journal

    async def evaluate_and_journal(
        self,
        request: PolicyEvaluationInput,
        *,
        policy: LayeredPolicy | None = None,
        downstream_transition: str | None = None,
        supplemental_rationale: str | None = None,
        causation_id: str | None = None,
    ) -> PolicyDecisionRecord:
        record = self.evaluator.evaluate(
            request,
            policy=policy,
            downstream_transition=downstream_transition,
            supplemental_rationale=supplemental_rationale,
        )
        if not verify_policy_decision_record(record):
            raise ValueError("derived policy decision explanation failed verification")
        draft = policy_decision_journal_draft(record, causation_id=causation_id)
        event = await self.journal.append(draft)
        if event.payload_hash != record.fingerprint():
            raise ValueError("journaled policy decision payload hash mismatch")
        return record


__all__ = [
    "PolicyDecisionService",
    "PolicyJournalPort",
    "policy_decision_journal_draft",
    "verify_policy_decision_record",
]

