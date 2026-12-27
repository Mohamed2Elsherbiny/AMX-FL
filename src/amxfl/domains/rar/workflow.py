"""End-to-end deterministic RAR capability workflow for AMX-FL 3.0 P4.

The workflow is a declarative :class:`WorkflowSpec` whose eight steps map one-to-one
to the versioned RAR contracts. It requires only an initial ``session`` snapshot that
contains ``learning_objective``; the policy gate fails closed if that context or
evidence is unavailable. The final step proposes a state change through the State
Manager instead of writing state directly.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import Field, model_validator

from amxfl.context.knowledge import KnowledgeService
from amxfl.coordination import (
    Budget,
    CapabilityAgent,
    CapabilityRegistry,
    ContractCatalog,
    PermittedScope,
    StepOutputRef,
    StepSpec,
)
from amxfl.core.contracts import InteractionTurn, StrictModel
from amxfl.domains.rar.agents import (
    RarEquityAgent,
    RarKnowledgeRetrievalAgent,
    RarModeratorAgent,
    RarOutcomeRecorderAgent,
    RarPedagogicalEvaluationAgent,
    RarPolicyGateAgent,
    RarResponseValidationAgent,
    RarTutorDraftAgent,
)
from amxfl.domains.rar.contracts import (
    RAR_ASSESSMENT_CAPABILITY,
    RAR_ASSESSMENT_IN,
    RAR_ASSESSMENT_OUT,
    RAR_CAPABILITY_VERSION,
    RAR_CONTRACTS,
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
)
from amxfl.domains.rar.policy import (
    RAR_POLICY_ID,
    RAR_POLICY_VERSION,
    build_rar_policy,
)
from amxfl.policies.audit import PolicyDecisionService
from amxfl.policies.interventions import InterventionRegistry, load_default_catalog
from amxfl.policies.layered import LayeredPolicy
from amxfl.runtime.workflow import RecoveryPolicy, WorkflowSpec

RAR_WORKFLOW_ID = "rar.tutoring"
RAR_WORKFLOW_VERSION = "1.0.0"

RAR_CONTRACT_OUTPUTS: dict[str, str] = {
    RAR_KNOWLEDGE_IN: RAR_KNOWLEDGE_OUT,
    RAR_ASSESSMENT_IN: RAR_ASSESSMENT_OUT,
    RAR_POLICY_IN: RAR_POLICY_OUT,
    RAR_TUTOR_IN: RAR_TUTOR_OUT,
    RAR_VALIDATION_IN: RAR_VALIDATION_OUT,
    RAR_EVALUATION_IN: RAR_EVALUATION_OUT,
    RAR_EQUITY_IN: RAR_EQUITY_OUT,
    RAR_OUTCOME_IN: RAR_OUTCOME_OUT,
}


class RarWorkflowInput(StrictModel):
    """Deterministic input required to materialize an end-to-end RAR workflow."""

    session_id: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    learner_message: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    knowledge_query_text: str | None = None
    misconception_target: str | None = None
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    participant_ids: tuple[str, ...] = ()
    turns: tuple[InteractionTurn, ...] = ()
    equity_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    uncertainty_known: bool = True
    uncertainty_value: float | None = Field(default=0.1, ge=0.0, le=1.0)
    downstream_transition: str | None = "tutor_draft"

    @model_validator(mode="after")
    def _validate_uncertainty(self) -> RarWorkflowInput:
        if self.uncertainty_known and self.uncertainty_value is None:
            raise ValueError("known uncertainty requires uncertainty_value")
        if not self.uncertainty_known and self.uncertainty_value is not None:
            raise ValueError("unknown uncertainty must not carry uncertainty_value")
        return self


def register_rar_contracts(catalog: ContractCatalog) -> ContractCatalog:
    """Register every versioned RAR input/output contract in a catalog."""
    for input_id, (input_model, output_model) in RAR_CONTRACTS.items():
        output_id = RAR_CONTRACT_OUTPUTS[input_id]
        catalog.register_input(input_id, input_model)
        catalog.register_output(output_id, output_model)
    return catalog


def rar_contract_catalog() -> ContractCatalog:
    """Create a catalog containing only the RAR extension contracts."""
    return register_rar_contracts(ContractCatalog())


def build_rar_agents(
    *,
    knowledge_service: KnowledgeService,
    decision_service: PolicyDecisionService,
    interventions: InterventionRegistry | None = None,
    policy: LayeredPolicy | None = None,
    validator: Any | None = None,
) -> tuple[CapabilityAgent, ...]:
    """Construct the eight deterministic RAR capability agents."""
    catalog = interventions or load_default_catalog()
    agents: list[CapabilityAgent] = [
        RarKnowledgeRetrievalAgent(knowledge_service=knowledge_service),
        RarModeratorAgent(interventions=catalog),
        RarPolicyGateAgent(
            decision_service=decision_service,
            policy=policy if policy is not None else build_rar_policy(),
        ),
        RarTutorDraftAgent(interventions=catalog),
        RarResponseValidationAgent(validator=validator, interventions=catalog),
        RarPedagogicalEvaluationAgent(),
        RarEquityAgent(),
        RarOutcomeRecorderAgent(),
    ]
    return tuple(agents)


def register_rar_capabilities(
    registry: CapabilityRegistry,
    *,
    knowledge_service: KnowledgeService,
    decision_service: PolicyDecisionService,
    interventions: InterventionRegistry | None = None,
    policy: LayeredPolicy | None = None,
    validator: Any | None = None,
) -> tuple[CapabilityAgent, ...]:
    """Build and register the deterministic RAR capability agents."""
    agents = build_rar_agents(
        knowledge_service=knowledge_service,
        decision_service=decision_service,
        interventions=interventions,
        policy=policy,
        validator=validator,
    )
    for agent in agents:
        registry.register(agent)
    return agents


def _step(
    *,
    step_id: str,
    capability: str,
    input_contract: str,
    output_contract: str,
    structured_input: dict[str, Any] | None = None,
    input_refs: dict[str, StepOutputRef] | None = None,
    permitted_scope: PermittedScope | None = None,
) -> StepSpec:
    return StepSpec(
        step_id=step_id,
        capability=capability,
        capability_version=RAR_CAPABILITY_VERSION,
        input_contract=input_contract,
        output_contract=output_contract,
        structured_input=structured_input or {},
        input_refs=input_refs or {},
        budget=Budget(
            deadline_ms=5_000,
            max_tokens=2_000,
            max_attempts=1,
            max_tool_calls=0,
        ),
        permitted_scope=permitted_scope or PermittedScope(),
    )


def build_rar_workflow(
    workflow_input: RarWorkflowInput,
    *,
    workflow_id: str = RAR_WORKFLOW_ID,
    workflow_version: str = RAR_WORKFLOW_VERSION,
    extra_steps: Iterable[StepSpec] = (),
) -> WorkflowSpec:
    """Build the sequential RAR tutoring workflow bound to validated contracts."""
    query_text = workflow_input.knowledge_query_text or workflow_input.learner_message
    session_scope = PermittedScope(state_scopes=("session",))
    policy_struct: dict[str, Any] = {
        "policy_id": RAR_POLICY_ID,
        "policy_version": RAR_POLICY_VERSION,
        "uncertainty_known": workflow_input.uncertainty_known,
        "uncertainty_value": workflow_input.uncertainty_value,
        "downstream_transition": workflow_input.downstream_transition,
    }
    steps: list[StepSpec] = [
        _step(
            step_id="knowledge",
            capability=RAR_KNOWLEDGE_CAPABILITY,
            input_contract=RAR_KNOWLEDGE_IN,
            output_contract=RAR_KNOWLEDGE_OUT,
            structured_input={
                "text": query_text,
                "session_id": workflow_input.session_id,
                "learner_id": workflow_input.learner_id,
            },
        ),
        _step(
            step_id="moderator",
            capability=RAR_ASSESSMENT_CAPABILITY,
            input_contract=RAR_ASSESSMENT_IN,
            output_contract=RAR_ASSESSMENT_OUT,
            structured_input={
                "learner_id": workflow_input.learner_id,
                "learner_message": workflow_input.learner_message,
                "learning_objective": workflow_input.learning_objective,
                "misconception_target": workflow_input.misconception_target,
            },
            input_refs={
                "evidence_retrieval": StepOutputRef(
                    step_id="knowledge", field="retrieval"
                )
            },
        ),
        _step(
            step_id="policy_gate",
            capability=RAR_POLICY_CAPABILITY,
            input_contract=RAR_POLICY_IN,
            output_contract=RAR_POLICY_OUT,
            structured_input=policy_struct,
            input_refs={
                "requested_actions": StepOutputRef(
                    step_id="moderator", field="requested_actions"
                ),
                "confidence": StepOutputRef(
                    step_id="moderator", field="confidence"
                ),
                "contains_ground_truth": StepOutputRef(
                    step_id="moderator", field="contains_ground_truth"
                ),
                "evidence_retrieval": StepOutputRef(
                    step_id="knowledge", field="retrieval"
                ),
            },
            permitted_scope=session_scope,
        ),
        _step(
            step_id="tutor",
            capability=RAR_TUTOR_CAPABILITY,
            input_contract=RAR_TUTOR_IN,
            output_contract=RAR_TUTOR_OUT,
            structured_input={
                "learner_id": workflow_input.learner_id,
                "learner_message": workflow_input.learner_message,
                "learning_objective": workflow_input.learning_objective,
                "misconception_target": workflow_input.misconception_target,
            },
            input_refs={
                "assessment": StepOutputRef(
                    step_id="moderator", field="assessment"
                ),
                "decision": StepOutputRef(
                    step_id="policy_gate", field="decision_record"
                ),
                "evidence_retrieval": StepOutputRef(
                    step_id="knowledge", field="retrieval"
                ),
            },
        ),
        _step(
            step_id="validation",
            capability=RAR_VALIDATION_CAPABILITY,
            input_contract=RAR_VALIDATION_IN,
            output_contract=RAR_VALIDATION_OUT,
            structured_input={
                "session_id": workflow_input.session_id,
                "learner_id": workflow_input.learner_id,
                "learning_objective": workflow_input.learning_objective,
                "answer_keys": workflow_input.answer_keys,
                "constraints": workflow_input.constraints,
                "metadata": workflow_input.metadata,
            },
            input_refs={
                "assessment": StepOutputRef(
                    step_id="moderator", field="assessment"
                ),
                "draft_text": StepOutputRef(step_id="tutor", field="draft_text"),
                "intervention_id": StepOutputRef(
                    step_id="tutor", field="intervention_id"
                ),
                "evidence_retrieval": StepOutputRef(
                    step_id="knowledge", field="retrieval"
                ),
            },
        ),
        _step(
            step_id="evaluation",
            capability=RAR_EVALUATION_CAPABILITY,
            input_contract=RAR_EVALUATION_IN,
            output_contract=RAR_EVALUATION_OUT,
            input_refs={
                "intervention_id": StepOutputRef(
                    step_id="tutor", field="intervention_id"
                ),
                "assessment": StepOutputRef(
                    step_id="moderator", field="assessment"
                ),
                "draft_text": StepOutputRef(step_id="tutor", field="draft_text"),
                "validation_report": StepOutputRef(
                    step_id="validation", field="report"
                ),
                "evidence_retrieval": StepOutputRef(
                    step_id="knowledge", field="retrieval"
                ),
            },
        ),
        _step(
            step_id="equity",
            capability=RAR_EQUITY_CAPABILITY,
            input_contract=RAR_EQUITY_IN,
            output_contract=RAR_EQUITY_OUT,
            structured_input={
                "session_id": workflow_input.session_id,
                "participant_ids": workflow_input.participant_ids,
                "turns": tuple(
                    turn.model_dump(mode="python") for turn in workflow_input.turns
                ),
                "threshold": workflow_input.equity_threshold,
            },
        ),
        _step(
            step_id="outcome",
            capability=RAR_OUTCOME_CAPABILITY,
            input_contract=RAR_OUTCOME_IN,
            output_contract=RAR_OUTCOME_OUT,
            structured_input={
                "session_id": workflow_input.session_id,
                "learner_id": workflow_input.learner_id,
                "turn_metadata": workflow_input.metadata,
            },
            input_refs={
                "response_text": StepOutputRef(
                    step_id="tutor", field="draft_text"
                ),
                "intervention_id": StepOutputRef(
                    step_id="tutor", field="intervention_id"
                ),
                "decision_id": StepOutputRef(
                    step_id="policy_gate", field="decision_id"
                ),
                "validation_report": StepOutputRef(
                    step_id="validation", field="report"
                ),
                "evaluation": StepOutputRef(
                    step_id="evaluation", field="evaluation"
                ),
                "equity_report": StepOutputRef(
                    step_id="equity", field="report"
                ),
            },
            permitted_scope=session_scope,
        ),
        *extra_steps,
    ]
    return WorkflowSpec(
        workflow_id=workflow_id,
        workflow_version=workflow_version,
        steps=tuple(steps),
        budget=Budget(
            deadline_ms=30_000,
            max_tokens=12_000,
            max_attempts=1,
            max_tool_calls=0,
        ),
        permitted_scope=PermittedScope(state_scopes=("session",)),
        state_scope_ids={"session": workflow_input.session_id},
        recovery=RecoveryPolicy(
            retry_on_timeout=False,
            retry_on_retryable_failure=False,
            retry_on_agent_exception=False,
            retry_on_malformed=False,
        ),
    )


def workflow_step_ids(workflow: WorkflowSpec) -> tuple[str, ...]:
    """Return declared step ids in execution order."""
    return tuple(step.step_id for step in workflow.steps)


def rar_contract_ids() -> tuple[str, ...]:
    """Return all registered RAR contract ids in deterministic order."""
    ids: list[str] = []
    for input_id in RAR_CONTRACTS:
        ids.extend((input_id, RAR_CONTRACT_OUTPUTS[input_id]))
    return tuple(ids)


__all__ = [
    "RAR_CONTRACT_OUTPUTS",
    "RAR_WORKFLOW_ID",
    "RAR_WORKFLOW_VERSION",
    "RarWorkflowInput",
    "build_rar_agents",
    "build_rar_workflow",
    "rar_contract_catalog",
    "rar_contract_ids",
    "register_rar_capabilities",
    "register_rar_contracts",
    "workflow_step_ids",
]
