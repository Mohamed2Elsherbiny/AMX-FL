"""Deterministic RAR v3 composition helpers shared by P4 tests."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from amxfl.context.knowledge import KnowledgeService
from amxfl.coordination import CapabilityRegistry
from amxfl.core.contracts import InteractionTurn, Provenance
from amxfl.domains.rar import (
    RarWorkflowInput,
    build_rar_workflow,
    rar_contract_catalog,
    register_rar_capabilities,
)
from amxfl.governance.models import Principal
from amxfl.integration.environment import EnvironmentTurnResult
from amxfl.knowledge import KnowledgeDocument
from amxfl.policies.audit import PolicyDecisionService
from amxfl.policies.evaluator import LayeredPolicyEvaluator
from amxfl.runtime import InMemoryJournal, RuntimeSupervisor
from amxfl.state.models import StateEnvelope


def rar_documents() -> tuple[KnowledgeDocument, ...]:
    return (
        KnowledgeDocument(
            document_id="linear-1",
            content=(
                "To solve 2x + 3 = 11, subtract 3 from both sides and divide both "
                "sides by 2. Check the answer by substitution."
            ),
            source_id="materials",
            source_type="learning_material",
            metadata={"title": "Solving linear equations", "topic": "algebra"},
        ),
    )


def make_knowledge_service(*, empty: bool = False) -> KnowledgeService:
    return KnowledgeService.from_documents(
        source_id="materials",
        documents=() if empty else rar_documents(),
    )


def make_workflow_input(
    *,
    session_id: str = "sess-rar-1",
    learner_id: str = "learner-1",
    learner_message: str = "Can you just give me the answer?",
    learning_objective: str = "Solve 2x + 3 = 11",
    answer_keys: tuple[str, ...] = ("4",),
    constraints: Mapping[str, Any] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> RarWorkflowInput:
    return RarWorkflowInput(
        session_id=session_id,
        learner_id=learner_id,
        learner_message=learner_message,
        learning_objective=learning_objective,
        knowledge_query_text=f"{learner_message} solve 2x + 3 = 11 linear equations",
        answer_keys=answer_keys,
        constraints=dict(constraints or {}),
        metadata=dict(
            metadata
            if metadata is not None
            else {"topic": "linear_equations", "email": "learner@example.test"}
        ),
        participant_ids=(learner_id, "learner-2"),
        turns=(
            InteractionTurn(
                speaker_id=learner_id,
                role="learner",
                text="I am stuck on the first step.",
            ),
        ),
        equity_threshold=0.85,
    )


async def seed_session(
    supervisor: RuntimeSupervisor,
    *,
    session_id: str = "sess-rar-1",
    objective: str = "Solve 2x + 3 = 11",
) -> StateEnvelope:
    envelope = StateEnvelope(
        scope="session",
        scope_id=session_id,
        revision=1,
        value={"session_id": session_id, "learning_objective": objective},
        provenance=Provenance(
            kind="observed", source="test", method="initial_session", confidence=1.0
        ),
    )
    await supervisor.state_manager.snapshots.restore(envelope)
    return envelope


def make_rar_supervisor(
    *,
    knowledge: KnowledgeService | None = None,
    empty_knowledge: bool = False,
) -> tuple[
    RuntimeSupervisor,
    CapabilityRegistry,
    InMemoryJournal,
    tuple[Any, ...],
]:
    catalog = rar_contract_catalog()
    registry = CapabilityRegistry()
    policy_journal = InMemoryJournal()
    decision_service = PolicyDecisionService(
        LayeredPolicyEvaluator(), policy_journal
    )
    agents = register_rar_capabilities(
        registry,
        knowledge_service=knowledge or make_knowledge_service(empty=empty_knowledge),
        decision_service=decision_service,
    )
    supervisor = RuntimeSupervisor.create(registry=registry, contracts=catalog)
    return supervisor, registry, policy_journal, agents


class RarWorkflowTurnProcessor:
    """Non-WebXR turn processor backed by the complete v3 RAR workflow."""

    def __init__(
        self,
        supervisor: RuntimeSupervisor,
        *,
        objectives: Mapping[str, str],
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self.supervisor = supervisor
        self.objectives = dict(objectives)
        self.metadata = dict(metadata or {})
        self.calls = 0

    async def process_turn(
        self,
        *,
        session_id: str,
        learner_id: str,
        text: str,
        metadata: Mapping[str, Any],
        answer_keys: tuple[str, ...],
        constraints: Mapping[str, Any],
        principal: Principal,
        consent_id: str | None,
    ) -> EnvironmentTurnResult:
        self.calls += 1
        run_id = f"run_adapter_{self.calls}"
        trace_id = f"trace_adapter_{self.calls}"
        workflow = build_rar_workflow(
            make_workflow_input(
                session_id=session_id,
                learner_id=learner_id,
                learner_message=text,
                learning_objective=self.objectives[session_id],
                answer_keys=answer_keys,
                constraints=constraints,
                metadata={**self.metadata, **dict(metadata)},
            )
        )
        result = await self.supervisor.run(
            workflow, run_id=run_id, trace_id=trace_id
        )
        if result.status != "completed" or result.output is None:
            failure = result.failure
            return EnvironmentTurnResult(
                status="failed",
                failure_code=failure.code if failure is not None else "workflow_failed",
                failure_message=(
                    failure.message if failure is not None else "RAR workflow failed"
                ),
            )
        return EnvironmentTurnResult(
            status="delivered",
            response_text=result.output["response_text"],
            intervention_id=result.output["intervention_id"],
            validation_report_id=result.output["validation_report_id"],
            turn_id=f"turn_{self.calls}",
            trace_id=trace_id,
        )
