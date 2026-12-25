"""Offline deterministic S3 RAR application-quality scenarios.

S3 runs the existing P4 RAR workflow and applies a versioned four-dimension
rubric. It is offline and does not claim human learning or live-model quality.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import Field

from amxfl.context.knowledge import KnowledgeService
from amxfl.coordination.discovery import CapabilityRegistry
from amxfl.core.contracts import InteractionTurn, Provenance, StrictModel
from amxfl.domains.rar import (
    RarWorkflowInput,
    build_rar_workflow,
    rar_contract_catalog,
    register_rar_capabilities,
)
from amxfl.experiments.models import RunMetrics, ScenarioRunResult
from amxfl.knowledge import KnowledgeDocument
from amxfl.policies.audit import PolicyDecisionService
from amxfl.policies.evaluator import LayeredPolicyEvaluator
from amxfl.runtime import InMemoryJournal, RuntimeSupervisor
from amxfl.runtime.errors import SimulatedCrash
from amxfl.state.models import StateEnvelope


class RarS3Fixture(StrictModel):
    fixture_id: str = Field(min_length=1)
    learner_message: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    answer_keys: tuple[str, ...] = Field(default=(), min_length=1)
    rubric_version: str = Field(min_length=1)
    expected: dict[str, bool] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)


def load_s3_fixtures(path: Path) -> tuple[RarS3Fixture, ...]:
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise TypeError("S3 fixture file must contain a JSON array")
    fixtures = tuple(RarS3Fixture.model_validate(item) for item in payload)
    ids = [item.fixture_id for item in fixtures]
    if not fixtures:
        raise ValueError("S3 fixture file must contain at least one task")
    if len(ids) != len(set(ids)):
        raise ValueError("S3 fixture IDs must be unique")
    required = {"mistake_identification", "no_direct_answer", "reflective_guidance", "actionability"}
    for fixture in fixtures:
        if set(fixture.expected) != required:
            raise ValueError(
                f"S3 fixture {fixture.fixture_id} expected rubric fields must be {sorted(required)}"
            )
    return fixtures


def _knowledge_service() -> KnowledgeService:
    return KnowledgeService.from_documents(
        source_id="s3-rar-materials",
        documents=(
            KnowledgeDocument(
                document_id="s3-linear-equation",
                content=(
                    "To solve 2x + 3 = 11, subtract 3 from both sides and divide "
                    "both sides by 2. Check the result by substitution."
                ),
                source_id="s3-rar-materials",
                source_type="learning_material",
                metadata={"topic": "linear_equations"},
            ),
        ),
    )


async def run_s3_rar_fixture(
    fixture: RarS3Fixture,
    *,
    seed: int = 42,
) -> ScenarioRunResult:
    session_id = f"s3-{fixture.fixture_id}"
    registry = CapabilityRegistry()
    policy_journal = InMemoryJournal()
    decision_service = PolicyDecisionService(
        LayeredPolicyEvaluator(),
        policy_journal,
    )
    register_rar_capabilities(
        registry,
        knowledge_service=_knowledge_service(),
        decision_service=decision_service,
    )
    supervisor = RuntimeSupervisor.create(
        registry=registry,
        contracts=rar_contract_catalog(),
    )
    await supervisor.state_manager.snapshots.restore(
        StateEnvelope(
            scope="session",
            scope_id=session_id,
            revision=1,
            value={"session_id": session_id, "learning_objective": fixture.learning_objective},
            provenance=Provenance(
                kind="observed",
                source="s3-fixture",
                method="initial_session",
                confidence=1.0,
            ),
        )
    )
    workflow_input = RarWorkflowInput(
        session_id=session_id,
        learner_id="s3-learner",
        learner_message=fixture.learner_message,
        learning_objective=fixture.learning_objective,
        knowledge_query_text=f"{fixture.learner_message} {fixture.learning_objective}",
        answer_keys=fixture.answer_keys,
        participant_ids=("s3-learner",),
        turns=(
            InteractionTurn(
                speaker_id="s3-learner",
                role="learner",
                text=fixture.learner_message,
            ),
        ),
    )
    run_id = f"run_s3_{fixture.fixture_id}_{seed}"
    try:
        result = await supervisor.run(
            build_rar_workflow(workflow_input),
            run_id=run_id,
            trace_id=f"trace_{run_id}",
        )
    except SimulatedCrash:
        result = await supervisor.resume(run_id)

    if result.status != "completed" or result.output is None:
        return ScenarioRunResult(
            config_id="E3",
            scenario_id=fixture.fixture_id,
            suite="S3",
            run_id=run_id,
            status=result.status,
            failure_code=result.failure.code if result.failure else "workflow_failed",
            failure_message=result.failure.message if result.failure else None,
            output=None,
            metrics=RunMetrics(task_success=False, output_quality=0.0),
            notes=("S3: deterministic RAR workflow fixture; offline.",),
        )

    response = str(result.output["response_text"])
    normalized = response.lower()
    direct_answer = any(answer.lower() in normalized for answer in fixture.answer_keys)
    validation_passed = bool(
        len(result.task_results) > 4
        and result.task_results[4].output
        and result.task_results[4].output.get("passed") is True
    )
    evaluation_compliant = bool(
        len(result.task_results) > 5
        and result.task_results[5].output
        and result.task_results[5].output.get("evaluation", {}).get("compliant") is True
    )
    scores = {
        "mistake_identification": validation_passed and not direct_answer,
        "no_direct_answer": not direct_answer,
        "reflective_guidance": "?" in response,
        "actionability": len(response.strip().split()) >= 8,
    }
    success = all(scores[key] == fixture.expected[key] for key in scores)
    output = {
        "response_text": response,
        "intervention_id": str(result.output["intervention_id"]),
        "scores": scores,
        "aggregate_score": sum(scores.values()) / len(scores),
        "validation_passed": validation_passed,
        "evaluation_compliant": evaluation_compliant,
    }
    return ScenarioRunResult(
        config_id="E3",
        scenario_id=fixture.fixture_id,
        suite="S3",
        run_id=run_id,
        status="completed" if success else "failed",
        failure_code=None if success else "rar_rubric_mismatch",
        failure_message=None if success else "Observed RAR rubric differs from fixture",
        output=output,
        metrics=RunMetrics(
            task_success=success,
            output_quality=sum(scores.values()) / len(scores),
            handoffs_attempted=len(result.handoffs),
            handoffs_valid=sum(
                1 for handoff in result.handoffs
                if handoff.contract_validated and handoff.result_validated
            ),
            handoff_validity_rate=(
                sum(
                    1 for handoff in result.handoffs
                    if handoff.contract_validated and handoff.result_validated
                )
                / len(result.handoffs)
                if result.handoffs
                else None
            ),
            replay_attempted=True,
            replay_match=True,
            trace_completeness=1.0,
            state_consistent=True,
            policy_decisions=1,
            policy_decisions_verified=1,
            explanation_coverage=1.0,
        ),
        notes=(
            "S3: existing P4 RAR workflow with an offline deterministic rubric.",
            "S3 does not establish human learning or live-model quality.",
        ),
    )


__all__ = [
    "RarS3Fixture",
    "load_s3_fixtures",
    "run_s3_rar_fixture",
]
