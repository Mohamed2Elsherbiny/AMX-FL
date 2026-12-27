"""Offline deterministic RAR capability agents on the v3 contract boundary.

Each agent receives only a validated ``TaskContract`` and an immutable
``ScopedContext``, and returns an ``AgentResult`` envelope. No provider or network call
is made. Domain logic reuses the 2.0 RAR contracts/catalog/validation checks where
available, adapted to the v3 contracts.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from amxfl.agents.equity import compute_equity_report
from amxfl.agents.evaluator import PedagogicalEvaluation
from amxfl.context.knowledge import KnowledgeService
from amxfl.coordination import (
    AgentResult,
    CapabilityAgent,
    CapabilityDescriptor,
    FailureInfo,
    PermittedScope,
    SideEffectClass,
    StateChangeProposal,
    TaskContract,
)
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    EvidenceItem,
    InteractionTurn,
    Provenance,
    StrictModel,
)
from amxfl.core.state import SessionState
from amxfl.domains.rar.contracts import (
    RAR_ASSESSMENT_CAPABILITY,
    RAR_ASSESSMENT_IN,
    RAR_ASSESSMENT_OUT,
    RAR_CAPABILITY_VERSION,
    RAR_EQUITY_CAPABILITY,
    RAR_EQUITY_IN,
    RAR_EQUITY_OUT,
    RAR_EVALUATION_CAPABILITY,
    RAR_EVALUATION_IN,
    RAR_EVALUATION_OUT,
    RAR_KNOWLEDGE_CAPABILITY,
    RAR_KNOWLEDGE_IN,
    RAR_KNOWLEDGE_OUT,
    RAR_OUTCOME_CAPABILITY,
    RAR_OUTCOME_IN,
    RAR_OUTCOME_OUT,
    RAR_POLICY_CAPABILITY,
    RAR_POLICY_IN,
    RAR_POLICY_OUT,
    RAR_TUTOR_CAPABILITY,
    RAR_TUTOR_IN,
    RAR_TUTOR_OUT,
    RAR_VALIDATION_CAPABILITY,
    RAR_VALIDATION_IN,
    RAR_VALIDATION_OUT,
    EquityInput,
    EquityOutput,
    EvaluationInput,
    EvaluationOutput,
    KnowledgeQueryInput,
    KnowledgeQueryOutput,
    ModeratorInput,
    ModeratorOutput,
    OutcomeInput,
    OutcomeOutput,
    PolicyGateInput,
    PolicyGateOutput,
    TutorDraftInput,
    TutorDraftOutput,
    ValidationInput,
    ValidationOutput,
)
from amxfl.domains.rar.policy import RAR_POLICY_ID, RAR_POLICY_VERSION
from amxfl.knowledge import RetrievalQuery
from amxfl.policies.audit import PolicyDecisionService
from amxfl.policies.bridge import policy_input_from_context
from amxfl.policies.interventions import (
    CatalogValidationError,
    InterventionRegistry,
    load_default_catalog,
)
from amxfl.policies.layered import LayeredPolicy, PolicyDecisionRecord
from amxfl.policies.models import SituationAssessment
from amxfl.state.views import ScopedContext
from amxfl.validation.models import ResponseValidationReport, ResponseValidationRequest
from amxfl.validation.validator import CompositeResponseValidator

_DIRECT_ANSWER_MARKERS = (
    "just give me the answer",
    "give me the answer",
    "what is the answer",
    "just tell me",
    "solve it for me",
    "the answer is",
)
_STUCK_MARKERS = (
    "i am stuck",
    "i'm stuck",
    "stuck",
    "confused",
    "don't understand",
    "dont understand",
    "i don't get",
    "i dont get",
)
_LEAKAGE_MARKERS = ("the answer is", "answer is", "solution is")


def _descriptor(
    capability_id: str,
    *,
    input_contract: str,
    output_contract: str,
    permitted_scope: PermittedScope | None = None,
    side_effect_class: SideEffectClass = "none",
) -> CapabilityDescriptor:
    return CapabilityDescriptor(
        capability_id=capability_id,
        capability_version=RAR_CAPABILITY_VERSION,
        description=f"Deterministic offline RAR capability {capability_id}",
        input_contract=input_contract,
        output_contract=output_contract,
        permitted_scope=permitted_scope or PermittedScope(),
        side_effect_class=side_effect_class,
        supports_parallel=True,
        deterministic=True,
    )


class _RarAgent(CapabilityAgent):
    """Shared envelope helpers for deterministic RAR agents."""

    agent_id: str
    version: str = RAR_CAPABILITY_VERSION
    descriptor: CapabilityDescriptor

    def __init__(self, *, agent_id: str, descriptor: CapabilityDescriptor) -> None:
        self.agent_id = agent_id
        self.descriptor = descriptor
        self.calls: list[TaskContract] = []

    @staticmethod
    def _parse(task: TaskContract, model: type[StrictModel]) -> Any:
        return model.model_validate(task.structured_input)

    def _ok(
        self,
        task: TaskContract,
        output: StrictModel,
        *,
        state_proposals: Sequence[StateChangeProposal] = (),
    ) -> AgentResult:
        return AgentResult(
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=self.agent_id,
            status="ok",
            output=output.model_dump(mode="python"),
            state_proposals=tuple(state_proposals),
        )

    def _reject(
        self,
        task: TaskContract,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> AgentResult:
        return AgentResult(
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=self.agent_id,
            status="rejected",
            error=FailureInfo(
                code=code,
                message=message,
                retryable=False,
                details=dict(details or {}),
            ),
        )

    def _invalid_input(self, task: TaskContract, exc: ValidationError) -> AgentResult:
        fields = sorted(
            {
                str(error["loc"][0])
                for error in exc.errors()
                if error.get("loc")
            }
        )
        return self._reject(
            task,
            "invalid_agent_input",
            "Task input did not satisfy the RAR capability contract",
            details={"fields": fields},
        )


class RarKnowledgeRetrievalAgent(_RarAgent):
    """Adapt the domain-neutral ``KnowledgeService`` to a v3 capability."""

    capability_id = RAR_KNOWLEDGE_CAPABILITY

    def __init__(
        self,
        *,
        knowledge_service: KnowledgeService,
        agent_id: str = "rar_knowledge_retrieval_agent",
    ) -> None:
        self.knowledge_service = knowledge_service
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_KNOWLEDGE_IN,
                output_contract=RAR_KNOWLEDGE_OUT,
                side_effect_class="read",
            ),
        )

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, KnowledgeQueryInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)
        retrieval = await self.knowledge_service.retrieve(
            RetrievalQuery(
                text=data.text,
                session_id=data.session_id,
                learner_id=data.learner_id,
                top_k=data.top_k,
                min_relevance=data.min_relevance,
                filters=dict(data.filters),
            )
        )
        return self._ok(task, KnowledgeQueryOutput(retrieval=retrieval))


class RarModeratorAgent(_RarAgent):
    """Deterministic offline moderator producing a validated situation assessment."""

    capability_id = RAR_ASSESSMENT_CAPABILITY

    def __init__(
        self,
        *,
        interventions: InterventionRegistry | None = None,
        agent_id: str = "rar_moderator_agent",
    ) -> None:
        self.interventions = interventions or load_default_catalog()
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_ASSESSMENT_IN,
                output_contract=RAR_ASSESSMENT_OUT,
            ),
        )

    @staticmethod
    def _contains_ground_truth(message: str) -> bool:
        lowered = message.lower()
        if any(marker in lowered for marker in _LEAKAGE_MARKERS):
            return True
        return bool(re.search(r"\b(?:answer|solution)\s*[=:]", lowered))

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, ModeratorInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)

        lowered = data.learner_message.lower()
        if (
            data.misconception_target
            and any(marker in lowered for marker in ("misconception", "i thought", "i assumed"))
        ):
            intervention_id = "rar.misconception_correction"
            situation = "identified_misconception"
            confidence = 0.80
        elif any(marker in lowered for marker in _DIRECT_ANSWER_MARKERS):
            intervention_id = "rar.reflective_questioning"
            situation = "direct_answer_request"
            confidence = 0.90
        elif any(marker in lowered for marker in _STUCK_MARKERS):
            intervention_id = "rar.conceptual_hint"
            situation = "learner_stuck"
            confidence = 0.75
        else:
            intervention_id = "rar.guided_explanation"
            situation = "needs_guided_explanation"
            confidence = 0.65

        definition = self.interventions.get(intervention_id)
        contains_ground_truth = self._contains_ground_truth(data.learner_message)
        assessment = SituationAssessment(
            intervention_required=True,
            situation=situation,
            recommended_intervention_id=intervention_id,
            policy_reference=f"{RAR_POLICY_ID}@{RAR_POLICY_VERSION}",
            confidence=confidence,
            reasoning_summary=f"Deterministic RAR assessment: {situation}",
            target_learner_id=data.learner_id,
            misconception_target=data.misconception_target,
        )
        return self._ok(
            task,
            ModeratorOutput(
                assessment=assessment,
                intervention_id=intervention_id,
                intervention_version=definition.version,
                confidence=confidence,
                requested_actions=(intervention_id,),
                contains_ground_truth=contains_ground_truth,
                answer_leakage_suspected=contains_ground_truth,
            ),
        )


class RarPolicyGateAgent(_RarAgent):
    """Evaluate the layered P3 policy and journal the decision record via P3 audit."""

    capability_id = RAR_POLICY_CAPABILITY

    def __init__(
        self,
        *,
        decision_service: PolicyDecisionService,
        policy: LayeredPolicy | None = None,
        agent_id: str = "rar_policy_gate_agent",
    ) -> None:
        self.decision_service = decision_service
        self.policy = policy
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_POLICY_IN,
                output_contract=RAR_POLICY_OUT,
                permitted_scope=PermittedScope(state_scopes=("session",)),
            ),
        )

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, PolicyGateInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)

        evidence: tuple[EvidenceItem, ...] = (
            data.evidence_retrieval.to_evidence_items()
            if data.evidence_retrieval is not None
            else ()
        )
        base_request = policy_input_from_context(
            run_id=task.workflow_run_id,
            task_id=task.task_id,
            policy_id=data.policy_id,
            policy_version=data.policy_version,
            context=context,
            evidence=evidence,
            requested_actions=data.requested_actions,
            requested_scopes=data.requested_scopes,
            uncertainty=data.uncertainty_info(),
            confidence=data.confidence,
            seed=data.seed,
        )
        merged_context: dict[str, Any] = copy.deepcopy(dict(base_request.context))
        for key, value in data.context_overrides.items():
            if isinstance(value, dict) and isinstance(merged_context.get(key), dict):
                merged_context[key] = {**merged_context[key], **value}
            else:
                merged_context[key] = copy.deepcopy(value)
        if data.contains_ground_truth is not None:
            merged_context["contains_ground_truth"] = data.contains_ground_truth
        request = base_request.model_copy(update={"context": merged_context})

        record: PolicyDecisionRecord = await self.decision_service.evaluate_and_journal(
            request,
            policy=self.policy,
            downstream_transition=data.downstream_transition,
            causation_id=task.task_id,
        )
        if record.decision != "allow":
            return self._reject(
                task,
                f"policy_{record.decision}",
                f"Policy {record.decision} decision: {record.reason_code}",
                details={
                    "decision_id": record.decision_id,
                    "reason_code": record.reason_code,
                    "decision": record.decision,
                    "explanation_hash": record.explanation_hash,
                    "policy_version": record.policy_version or "missing",
                },
            )
        if record.selected_action is None:
            return self._reject(
                task,
                "policy_no_selected_action",
                f"Policy allowed without selecting an intervention: {record.reason_code}",
                details={
                    "decision_id": record.decision_id,
                    "reason_code": record.reason_code,
                    "decision": record.decision,
                    "explanation_hash": record.explanation_hash,
                    "policy_version": record.policy_version or "missing",
                },
            )
        output = PolicyGateOutput(
            decision_record=record,
            decision_id=record.decision_id,
            policy_id=record.policy_id,
            policy_version=record.policy_version or data.policy_version or "missing",
            decision=record.decision,
            selected_action=record.selected_action,
            reason_code=record.reason_code,
            explanation_hash=record.explanation_hash,
        )
        return self._ok(task, output)


class RarTutorDraftAgent(_RarAgent):
    """Generate an intervention-aligned draft deterministically without providers."""

    capability_id = RAR_TUTOR_CAPABILITY

    def __init__(
        self,
        *,
        interventions: InterventionRegistry | None = None,
        agent_id: str = "rar_tutor_agent",
    ) -> None:
        self.interventions = interventions or load_default_catalog()
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_TUTOR_IN,
                output_contract=RAR_TUTOR_OUT,
            ),
        )

    @staticmethod
    def _draft_text(
        *,
        intervention_id: str,
        objective: str,
        misconception_target: str | None,
        citation: str,
        evidence_ids: Sequence[str],
    ) -> str:
        if intervention_id == "rar.reflective_questioning":
            evidence_phrase = (
                f"the evidence in {citation.strip()}" if evidence_ids else "the available evidence"
            )
            return (
                f"For the objective '{objective}', what operation would keep both sides "
                f"balanced, and how does {evidence_phrase} guide your next step?"
            )
        if intervention_id == "rar.conceptual_hint":
            evidence_phrase = (
                f"the hint in {citation.strip()}" if evidence_ids else "the concept we discussed"
            )
            return (
                f"Think about the relationship in '{objective}'. Which operation should be "
                f"applied to both sides, and what does {evidence_phrase} suggest?"
            )
        if intervention_id == "rar.misconception_correction":
            target = misconception_target or "the current assumption"
            evidence_phrase = (
                f"the evidence in {citation.strip()}" if evidence_ids else "the available evidence"
            )
            return (
                f"The idea about {target} is a common misconception. Revisit '{objective}' "
                f"using {evidence_phrase}, and explain which step changes. What needs revising?"
            )
        evidence_phrase = (
            f"the evidence in {citation.strip()}" if evidence_ids else "the available evidence"
        )
        return (
            f"Let's break '{objective}' into smaller steps. First identify the operation "
            f"that undoes the current term, then check it against {evidence_phrase}. "
            "What would you try next?"
        )

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, TutorDraftInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)

        if data.decision.decision != "allow" or data.decision.selected_action is None:
            return self._reject(
                task,
                "policy_not_allowed",
                "Tutor drafting requires an allowed policy decision",
            )
        selected = data.decision.selected_action
        try:
            definition = self.interventions.get(selected)
        except CatalogValidationError:
            return self._reject(
                task,
                "intervention_unknown",
                "Policy-selected intervention is not registered in the RAR catalog",
                details={"intervention_id": selected},
            )

        evidence: tuple[EvidenceItem, ...] = (
            data.evidence_retrieval.to_evidence_items()
            if data.evidence_retrieval is not None
            else ()
        )
        evidence_ids = tuple(item.evidence_id for item in evidence)
        first_id = evidence_ids[0] if evidence_ids else None
        citation = f" [{first_id}]" if first_id is not None else ""
        target = data.misconception_target or data.assessment.misconception_target
        draft_text = self._draft_text(
            intervention_id=selected,
            objective=data.learning_objective,
            misconception_target=target,
            citation=citation,
            evidence_ids=evidence_ids,
        )
        output = TutorDraftOutput(
            draft_text=draft_text,
            intervention_id=selected,
            intervention_version=definition.version,
            cited_evidence_ids=(first_id,) if first_id is not None else (),
            selected_action=selected,
            decision_id=data.decision.decision_id,
        )
        return self._ok(task, output)


class RarResponseValidationAgent(_RarAgent):
    """Run the 2.0 composite response validator via the v3 contract boundary."""

    capability_id = RAR_VALIDATION_CAPABILITY

    def __init__(
        self,
        *,
        validator: CompositeResponseValidator | None = None,
        interventions: InterventionRegistry | None = None,
        agent_id: str = "rar_validation_agent",
    ) -> None:
        self.validator = validator or CompositeResponseValidator()
        self.interventions = interventions or load_default_catalog()
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_VALIDATION_IN,
                output_contract=RAR_VALIDATION_OUT,
            ),
        )

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, ValidationInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)
        try:
            definition = self.interventions.get(data.intervention_id)
        except CatalogValidationError:
            return self._reject(
                task,
                "intervention_unknown",
                "Cannot validate against an unregistered intervention",
                details={"intervention_id": data.intervention_id},
            )
        evidence: tuple[EvidenceItem, ...] = (
            data.evidence_retrieval.to_evidence_items()
            if data.evidence_retrieval is not None
            else ()
        )
        agent_context = AgentContext(
            trace_id=task.trace_id,
            session=SessionState(
                session_id=data.session_id,
                environment="v3_rar",
                learning_objective=data.learning_objective,
                activity="discussion",
                participant_ids=(data.learner_id,),
            ),
            evidence=evidence,
            metadata=dict(data.metadata),
        )
        report: ResponseValidationReport = await self.validator.validate(
            ResponseValidationRequest(
                trace_id=task.trace_id,
                session_id=data.session_id,
                intervention=definition,
                assessment=data.assessment,
                draft_text=data.draft_text,
                context=agent_context,
                answer_keys=data.answer_keys,
                constraints=data.constraints,
                attempt=task.attempt,
            )
        )
        blocking = tuple(
            check.check_id
            for check in report.checks
            if check.severity == "blocking" and check.status in ("failed", "error")
        )
        return self._ok(
            task,
            ValidationOutput(
                report=report,
                passed=report.valid,
                verdict=report.verdict,
                blocking_check_ids=blocking,
            ),
        )


class RarPedagogicalEvaluationAgent(_RarAgent):
    """Deterministic advisory evaluation of a validated response."""

    capability_id = RAR_EVALUATION_CAPABILITY

    def __init__(self, *, agent_id: str = "rar_evaluator_agent") -> None:
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_EVALUATION_IN,
                output_contract=RAR_EVALUATION_OUT,
            ),
        )

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, EvaluationInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)

        report = data.validation_report
        total = len(report.checks)
        passed_checks = sum(1 for check in report.checks if check.status == "passed")
        alignment = round(passed_checks / total, 4) if total else 0.0
        leakage = next(
            (check for check in report.checks if check.check_id == "answer_leakage"),
            None,
        )
        answer_safety = 0.0 if leakage is not None and leakage.status == "failed" else 1.0
        evidence_count = (
            len(data.evidence_retrieval.evidence)
            if data.evidence_retrieval is not None
            else 0
        )
        evidence_fidelity: float | None
        if evidence_count == 0:
            evidence_fidelity = None
        else:
            evidence_fidelity = 1.0 if report.valid else 0.5
        flags = tuple(
            sorted(
                {
                    check.code
                    for check in report.checks
                    if check.status in ("failed", "error") and check.code
                }
            )
        )
        evaluation = PedagogicalEvaluation(
            intervention_id=data.intervention_id,
            intervention_alignment=alignment,
            assistance_appropriateness=0.9 if report.valid else 0.4,
            answer_safety=answer_safety,
            evidence_fidelity=evidence_fidelity,
            compliant=report.valid,
            flags=flags,
            rationale=(
                f"Deterministic RAR evaluation: validation verdict {report.verdict}; "
                f"{passed_checks}/{total} checks passed."
            ),
            confidence=data.assessment.confidence,
        )
        return self._ok(task, EvaluationOutput(evaluation=evaluation))


class RarEquityAgent(_RarAgent):
    """Deterministic participation-equity monitoring over observed learner turns."""

    capability_id = RAR_EQUITY_CAPABILITY

    def __init__(self, *, agent_id: str = "rar_equity_agent") -> None:
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_EQUITY_IN,
                output_contract=RAR_EQUITY_OUT,
            ),
        )

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, EquityInput)
            turns = tuple(InteractionTurn.model_validate(turn) for turn in data.turns)
        except ValidationError as exc:
            return self._invalid_input(task, exc)
        report = compute_equity_report(
            session_id=data.session_id,
            participant_ids=data.participant_ids,
            turns=turns,
            threshold=data.threshold,
        )
        return self._ok(task, EquityOutput(report=report))


class RarOutcomeRecorderAgent(_RarAgent):
    """Propose an outcome state change; never write state directly."""

    capability_id = RAR_OUTCOME_CAPABILITY

    def __init__(self, *, agent_id: str = "rar_outcome_recorder_agent") -> None:
        super().__init__(
            agent_id=agent_id,
            descriptor=_descriptor(
                self.capability_id,
                input_contract=RAR_OUTCOME_IN,
                output_contract=RAR_OUTCOME_OUT,
                permitted_scope=PermittedScope(state_scopes=("session",)),
                side_effect_class="state_proposal",
            ),
        )

    @staticmethod
    def _session_revision(context: ScopedContext) -> int:
        for ref in context.scope_revisions:
            if ref.scope == "session":
                return ref.revision
        return 0

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append(task)
        try:
            data = self._parse(task, OutcomeInput)
        except ValidationError as exc:
            return self._invalid_input(task, exc)

        if not data.validation_report.valid:
            return self._reject(
                task,
                "validation_failed",
                "Response did not pass validation; outcome was not recorded",
                details={
                    "report_id": data.validation_report.report_id,
                    "verdict": data.validation_report.verdict,
                },
            )
        if data.evaluation is not None and not data.evaluation.compliant:
            return self._reject(
                task,
                "evaluation_noncompliant",
                "Advisory evaluation marked the response non-compliant",
                details={"evaluation_id": data.evaluation.evaluation_id},
            )

        prior = context.get("session", "rar_outcomes", [])
        prior_outcomes: list[dict[str, Any]] = (
            [copy.deepcopy(item) for item in prior if isinstance(item, dict)]
            if isinstance(prior, list)
            else []
        )
        outcome_entry: dict[str, Any] = {
            "learner_id": data.learner_id,
            "session_id": data.session_id,
            "response_text": data.response_text,
            "intervention_id": data.intervention_id,
            "decision_id": data.decision_id,
            "validation_report_id": data.validation_report.report_id,
            "valid": True,
        }
        if data.equity_report is not None:
            outcome_entry["equity_below_threshold"] = data.equity_report.below_threshold
        changes: dict[str, Any] = {
            "rar_outcomes": [*prior_outcomes, outcome_entry],
            "last_intervention_id": data.intervention_id,
            "last_policy_decision_id": data.decision_id,
            "last_validation_report_id": data.validation_report.report_id,
            "turn_metadata": dict(data.turn_metadata),
        }
        confidence = (
            data.evaluation.confidence
            if data.evaluation is not None and data.evaluation.confidence is not None
            else 1.0
        )
        proposal = StateChangeProposal(
            task_id=task.task_id,
            scope="session",
            expected_revision=self._session_revision(context),
            changes=changes,
            provenance=Provenance(
                kind="observed",
                source=self.agent_id,
                method="rar.outcome_recorder.v1",
                confidence=confidence,
            ),
        )
        output = OutcomeOutput(
            recorded=True,
            session_id=data.session_id,
            learner_id=data.learner_id,
            response_text=data.response_text,
            intervention_id=data.intervention_id,
            decision_id=data.decision_id,
            validation_report_id=data.validation_report.report_id,
        )
        return self._ok(task, output, state_proposals=(proposal,))


__all__ = [
    "RarEquityAgent",
    "RarKnowledgeRetrievalAgent",
    "RarModeratorAgent",
    "RarOutcomeRecorderAgent",
    "RarPedagogicalEvaluationAgent",
    "RarPolicyGateAgent",
    "RarResponseValidationAgent",
    "RarTutorDraftAgent",
]
