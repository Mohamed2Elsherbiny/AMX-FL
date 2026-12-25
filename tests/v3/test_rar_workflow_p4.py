"""P4 end-to-end deterministic RAR capability workflow and replay tests."""
from __future__ import annotations

from typing import Any

import pytest

from amxfl.agents.evaluator import PedagogicalEvaluation
from amxfl.coordination import (
    Budget,
    ContractValidationError,
    PermittedScope,
    StepSpec,
    TaskContract,
)
from amxfl.domains.rar import (
    RAR_ASSESSMENT_CAPABILITY,
    RAR_ASSESSMENT_IN,
    RAR_CAPABILITIES,
    RAR_CONTRACTS,
    RAR_OUTCOME_IN,
    RAR_OUTCOME_OUT,
    RAR_POLICY_ID,
    RAR_POLICY_IN,
    RAR_POLICY_OUT,
    RAR_POLICY_VERSION,
    RAR_WORKFLOW_ID,
    RarModeratorAgent,
    RarOutcomeRecorderAgent,
    RarPolicyGateAgent,
    RarResponseValidationAgent,
    build_rar_policy,
    build_rar_workflow,
    rar_contract_catalog,
    workflow_step_ids,
)
from amxfl.knowledge import RetrievalQuery
from amxfl.policies.audit import PolicyDecisionService
from amxfl.policies.evaluator import LayeredPolicyEvaluator
from amxfl.policies.models import SituationAssessment
from amxfl.runtime import InMemoryJournal, replay_and_compare
from amxfl.runtime.workflow import RecoveryPolicy, WorkflowSpec
from amxfl.state.views import ContextEntry, ScopedContext, ScopeRevisionRef
from amxfl.validation.models import ResponseValidationReport
from tests.v3.support.rar import (
    make_knowledge_service as _knowledge_service,
)
from tests.v3.support.rar import (
    make_rar_supervisor as _supervisor,
)
from tests.v3.support.rar import (
    make_workflow_input as _workflow_input,
)
from tests.v3.support.rar import (
    seed_session as _seed_session,
)


async def test_rar_workflow_runs_end_to_end_with_contracts_policy_state_and_replay() -> None:
    supervisor, registry, policy_journal, agents = _supervisor()
    await _seed_session(supervisor)
    workflow = build_rar_workflow(_workflow_input())
    assert workflow.workflow_id == RAR_WORKFLOW_ID
    assert workflow_step_ids(workflow) == (
        "knowledge",
        "moderator",
        "policy_gate",
        "tutor",
        "validation",
        "evaluation",
        "equity",
        "outcome",
    )

    result = await supervisor.run(
        workflow, run_id="run_p4", trace_id="trace_p4"
    )

    assert result.status == "completed", result.failure
    assert result.failure is None
    assert result.output is not None
    assert result.output["recorded"] is True
    assert result.output["session_id"] == "sess-rar-1"
    assert result.output["learner_id"] == "learner-1"
    assert result.output["intervention_id"] == "rar.reflective_questioning"
    assert result.output["validation_report_id"]
    assert result.output["decision_id"].startswith("poldec_")

    assert len(result.handoffs) == 8
    assert all(
        handoff.contract_validated and handoff.result_validated
        for handoff in result.handoffs
    )
    assert [handoff.step_id for handoff in result.handoffs] == list(
        workflow_step_ids(workflow)
    )
    assert len(result.task_results) == 8
    assert all(item.status == "ok" for item in result.task_results)
    assert len(result.journal_events) > 0
    assert await supervisor.journal.verify_chain("run_p4")

    # The policy gate journals a verified content-minimized decision record.
    policy_events = await policy_journal.events("run_p4")
    assert len(policy_events) == 1
    decision_event = policy_events[0]
    assert decision_event.details["policy_id"] == RAR_POLICY_ID
    assert decision_event.details["policy_version"] == RAR_POLICY_VERSION
    assert decision_event.details["decision"] == "allow"
    assert decision_event.details["selected_action"] == "rar.reflective_questioning"
    assert decision_event.details["input_hash"]
    assert decision_event.details["explanation_hash"]
    # Sensitive raw learner content is not stored in the policy audit journal.
    dumped_policy = " ".join(event.model_dump_json() for event in policy_events)
    assert "Can you just give me the answer?" not in dumped_policy
    assert "learner@example.test" not in dumped_policy
    assert await policy_journal.verify_chain("run_p4")

    # The outcome step proposed and committed state through the State Manager.
    snapshots = await supervisor.state_manager.list_snapshots()
    assert len(snapshots) == 1
    session_snapshot = snapshots[0]
    assert session_snapshot.revision == 2
    assert session_snapshot.value["last_intervention_id"] == "rar.reflective_questioning"
    assert session_snapshot.value["last_policy_decision_id"] == result.output["decision_id"]
    assert len(session_snapshot.value["rar_outcomes"]) == 1
    assert session_snapshot.value["rar_outcomes"][0]["learner_id"] == "learner-1"
    assert session_snapshot.value["rar_outcomes"][0]["valid"] is True
    assert session_snapshot.value["rar_outcomes"][0]["equity_below_threshold"] is True
    assert session_snapshot.value["turn_metadata"] == {
        "topic": "linear_equations",
        "email": "learner@example.test",
    }
    await supervisor.state_manager.verify_rebuild("run_p4")

    calls_before_replay = [len(agent.calls) for agent in agents]  # type: ignore[attr-defined]
    replay_report = await replay_and_compare(
        result,
        result.manifest,
        registry=registry,
        contracts=supervisor.contracts,
    )
    assert replay_report.matched, replay_report.mismatches
    assert replay_report.replay_result is not None
    assert replay_report.replay_result.status == "completed"
    assert [len(agent.calls) for agent in agents] == calls_before_replay  # type: ignore[attr-defined]


async def test_rar_workflow_policy_denies_ground_truth_and_commits_no_state() -> None:
    supervisor, _, policy_journal, _ = _supervisor()
    await _seed_session(supervisor)
    workflow = build_rar_workflow(
        _workflow_input(learner_message="The answer is 4, just tell me.")
    )
    result = await supervisor.run(
        workflow, run_id="run_p4_leak", trace_id="trace_p4_leak"
    )
    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "policy_deny"
    assert result.failure.details["reason_code"] == "answer_leakage"
    assert result.output is None

    snapshots = await supervisor.state_manager.list_snapshots()
    assert snapshots[0].revision == 1
    assert "rar_outcomes" not in snapshots[0].value

    events = await policy_journal.events("run_p4_leak")
    assert len(events) == 1
    assert events[0].details["decision"] == "deny"
    assert events[0].details["reason_code"] == "answer_leakage"
    assert await policy_journal.verify_chain("run_p4_leak")


async def test_rar_workflow_denies_when_policy_evidence_is_missing() -> None:
    supervisor, _, policy_journal, _ = _supervisor(empty_knowledge=True)
    await _seed_session(supervisor)
    result = await supervisor.run(
        build_rar_workflow(_workflow_input()),
        run_id="run_p4_no_evidence",
        trace_id="trace_p4_no_evidence",
    )
    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "policy_deny"
    assert result.failure.details["reason_code"] == "evidence_missing"
    events = await policy_journal.events("run_p4_no_evidence")
    assert len(events) == 1
    assert events[0].details["decision"] == "deny"
    snapshots = await supervisor.state_manager.list_snapshots()
    assert snapshots[0].revision == 1


async def test_rar_contracts_register_and_unknown_contracts_fail_closed() -> None:
    catalog = rar_contract_catalog()
    for capability, (input_id, output_id) in RAR_CAPABILITIES.items():
        assert capability.startswith("rar.")
        assert input_id in RAR_CONTRACTS
        assert output_id.endswith(".out.v1")
    with pytest.raises(ContractValidationError):
        catalog.validate_input("rar.unknown.in.v1", {})
    with pytest.raises(ContractValidationError):
        catalog.validate_output("rar.unknown.out.v1", {})
    with pytest.raises(ContractValidationError):
        catalog.validate_input("rar.policy.in.v1", {})
    with pytest.raises(ContractValidationError):
        catalog.validate_output(RAR_OUTCOME_OUT, {"recorded": True})

    normalized = catalog.validate_input(
        RAR_ASSESSMENT_IN,
        {
            "learner_id": "l1",
            "learner_message": "I am stuck",
            "learning_objective": "Solve 2x + 3 = 11",
        },
    )
    assert normalized["learner_id"] == "l1"
    knowledge_input = catalog.validate_input(
        "rar.knowledge.in.v1",
        {"text": "solve equations"},
    )
    assert knowledge_input["text"] == "solve equations"
    assert RAR_OUTCOME_IN == "rar.outcome.in.v1"
    assert RAR_OUTCOME_OUT == "rar.outcome.out.v1"


async def test_rar_policy_gate_rejects_when_no_action_selected() -> None:
    service = PolicyDecisionService(
        LayeredPolicyEvaluator(), InMemoryJournal()
    )
    gate = RarPolicyGateAgent(
        decision_service=service,
        policy=build_rar_policy(adaptive_enabled=False),
    )
    retrieval = await _knowledge_service().retrieve(
        RetrievalQuery(
            query_id="rq-gate",
            text="solve 2x + 3 = 11 linear equations",
        )
    )
    task = TaskContract(
        task_id="task_gate",
        workflow_run_id="run_gate",
        step_id="policy_gate",
        capability="rar.policy_gate",
        capability_version="1.0.0",
        input_contract="rar.policy.in.v1",
        output_contract="rar.policy.out.v1",
        structured_input={
            "policy_id": RAR_POLICY_ID,
            "policy_version": RAR_POLICY_VERSION,
            "requested_actions": ("rar.reflective_questioning",),
            "uncertainty_known": True,
            "uncertainty_value": 0.1,
            "confidence": 0.9,
            "evidence_retrieval": retrieval.model_dump(mode="python"),
            "contains_ground_truth": False,
        },
        budget=Budget(
            deadline_ms=1000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(state_scopes=("session",)),
        trace_id="trace_gate",
    )
    context = ScopedContext(
        run_id="run_gate",
        task_id="task_gate",
        state_scopes=("session",),
        scope_revisions=(
            ScopeRevisionRef(scope="session", scope_id="sess-rar-1", revision=1),
        ),
    )
    # Put the learning objective in a context view via a minimal assembled context.
    context = context.model_copy(
        update={
            "entries": (
                ContextEntry(
                    scope="session",
                    key="learning_objective",
                    value="Solve 2x + 3 = 11",
                ),
            )
        }
    )
    result = await gate.execute(task, context)
    assert result.status == "rejected"
    assert result.error is not None
    assert result.error.code == "policy_no_selected_action"


async def test_rar_workflow_unknown_contract_or_capability_fails_closed() -> None:
    supervisor, _, _, _ = _supervisor()
    await _seed_session(supervisor)
    failing = WorkflowSpec(
        workflow_id="rar.bad",
        workflow_version="1.0.0",
        steps=(
            StepSpec(
                step_id="unknown_contract",
                capability=RAR_ASSESSMENT_CAPABILITY,
                capability_version="1.0.0",
                input_contract=RAR_ASSESSMENT_IN,
                output_contract="rar.unknown.out.v1",
                structured_input={
                    "learner_id": "l1",
                    "learner_message": "hello",
                    "learning_objective": "objective",
                },
                input_refs={},
                budget=Budget(
                    deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=0
                ),
                permitted_scope=PermittedScope(),
            ),
        ),
        budget=Budget(
            deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(state_scopes=("session",)),
        recovery=RecoveryPolicy(),
    )
    result = await supervisor.run(
        failing, run_id="run_p4_bad_contract", trace_id="trace_p4_bad_contract"
    )
    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "capability_not_found"
    assert result.output is None


async def test_rar_workflow_second_turn_appends_state_and_advances_revision() -> None:
    supervisor, _, _, _ = _supervisor()
    await _seed_session(supervisor)
    first = await supervisor.run(
        build_rar_workflow(_workflow_input()),
        run_id="run_multi_1",
        trace_id="trace_multi_1",
    )
    second = await supervisor.run(
        build_rar_workflow(_workflow_input()),
        run_id="run_multi_2",
        trace_id="trace_multi_2",
    )
    assert first.status == "completed", first.failure
    assert second.status == "completed", second.failure
    assert first.output is not None
    assert second.output is not None
    assert first.output["decision_id"] != second.output["decision_id"]

    snapshots = await supervisor.state_manager.list_snapshots()
    session_snapshot = snapshots[0]
    assert session_snapshot.revision == 3
    assert len(session_snapshot.value["rar_outcomes"]) == 2
    assert (
        session_snapshot.value["last_policy_decision_id"]
        == second.output["decision_id"]
    )
    assert session_snapshot.value["rar_outcomes"][0]["decision_id"] == first.output[
        "decision_id"
    ]
    await supervisor.state_manager.verify_rebuild("run_multi_2")


@pytest.mark.parametrize(
    ("case", "overrides", "has_context", "expected_code", "expected_reason"),
    [
        (
            "forbidden_action",
            {"requested_actions": ("reveal_answer",)},
            True,
            "policy_deny",
            "action_forbidden",
        ),
        (
            "unlisted_action",
            {"requested_actions": ("rar.unknown_action",)},
            True,
            "policy_deny",
            "action_not_permitted",
        ),
        (
            "missing_context",
            {},
            False,
            "policy_deny",
            "static_context_missing",
        ),
        (
            "unknown_uncertainty",
            {"uncertainty_known": False, "uncertainty_value": None},
            True,
            "policy_hold",
            "uncertainty_unknown",
        ),
        (
            "contextual_escalate",
            {"context_overrides": {"session": {"misconception_count": 3}}},
            True,
            "policy_escalate",
            "contextual_escalate",
        ),
        (
            "answer_leakage",
            {"contains_ground_truth": True},
            True,
            "policy_deny",
            "answer_leakage",
        ),
        (
            "evidence_missing",
            {"evidence_retrieval": None},
            True,
            "policy_deny",
            "evidence_missing",
        ),
    ],
)
async def test_rar_policy_gate_enforces_layered_fail_closed_outcomes(
    case: str,
    overrides: dict[str, Any],
    has_context: bool,
    expected_code: str,
    expected_reason: str,
) -> None:
    service = PolicyDecisionService(LayeredPolicyEvaluator(), InMemoryJournal())
    gate = RarPolicyGateAgent(
        decision_service=service,
        policy=build_rar_policy(),
    )
    retrieval = await _knowledge_service().retrieve(
        RetrievalQuery(
            query_id=f"rq-gate-{case}",
            text="solve 2x + 3 = 11 linear equations",
        )
    )
    structured_input: dict[str, Any] = {
        "policy_id": RAR_POLICY_ID,
        "policy_version": RAR_POLICY_VERSION,
        "requested_actions": ("rar.reflective_questioning",),
        "uncertainty_known": True,
        "uncertainty_value": 0.1,
        "confidence": 0.9,
        "evidence_retrieval": retrieval.model_dump(mode="python"),
        "contains_ground_truth": False,
    }
    structured_input.update(overrides)
    task = TaskContract(
        task_id=f"task_gate_{case}",
        workflow_run_id=f"run_gate_{case}",
        step_id="policy_gate",
        capability="rar.policy_gate",
        capability_version="1.0.0",
        input_contract=RAR_POLICY_IN,
        output_contract=RAR_POLICY_OUT,
        structured_input=structured_input,
        budget=Budget(
            deadline_ms=1000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(state_scopes=("session",)),
        trace_id=f"trace_gate_{case}",
    )
    entries = (
        (
            ContextEntry(
                scope="session",
                key="learning_objective",
                value="Solve 2x + 3 = 11",
            ),
        )
        if has_context
        else ()
    )
    context = ScopedContext(
        run_id=f"run_gate_{case}",
        task_id=f"task_gate_{case}",
        state_scopes=("session",),
        scope_revisions=(
            ScopeRevisionRef(scope="session", scope_id="sess-rar-1", revision=1),
        ),
        entries=entries,
    )
    result = await gate.execute(task, context)
    assert result.status == "rejected"
    assert result.error is not None
    assert result.error.code == expected_code
    assert result.error.details["reason_code"] == expected_reason
    assert result.error.details["decision_id"].startswith("poldec_")
    assert result.error.details["explanation_hash"]


async def test_rar_agents_reject_malformed_input_and_noncompliant_evaluation() -> None:
    moderator = RarModeratorAgent()
    malformed_task = TaskContract(
        task_id="task_malformed",
        workflow_run_id="run_malformed",
        step_id="moderator",
        capability="rar.moderator_assessment",
        capability_version="1.0.0",
        input_contract=RAR_ASSESSMENT_IN,
        output_contract="rar.assessment.out.v1",
        structured_input={"learner_id": "learner-1"},
        budget=Budget(
            deadline_ms=1000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(),
        trace_id="trace_malformed",
    )
    malformed = await moderator.execute(
        malformed_task,
        ScopedContext(run_id="run_malformed", task_id="task_malformed", state_scopes=()),
    )
    assert malformed.status == "rejected"
    assert malformed.error is not None
    assert malformed.error.code == "invalid_agent_input"
    assert set(malformed.error.details["fields"]) >= {
        "learner_message",
        "learning_objective",
    }

    report = ResponseValidationReport(valid=True, verdict="pass", checks=())
    evaluation = PedagogicalEvaluation(
        intervention_id="rar.reflective_questioning",
        intervention_alignment=1.0,
        assistance_appropriateness=0.9,
        answer_safety=1.0,
        evidence_fidelity=1.0,
        compliant=False,
        flags=("test_noncompliant",),
        rationale="deterministic test evaluation",
        confidence=0.8,
    )
    outcome_task = TaskContract(
        task_id="task_noncompliant",
        workflow_run_id="run_noncompliant",
        step_id="outcome",
        capability="rar.record_outcome",
        capability_version="1.0.0",
        input_contract="rar.outcome.in.v1",
        output_contract="rar.outcome.out.v1",
        structured_input={
            "session_id": "sess-rar-1",
            "learner_id": "learner-1",
            "response_text": "Reflective response",
            "intervention_id": "rar.reflective_questioning",
            "decision_id": "poldec_noncompliant",
            "validation_report": report.model_dump(mode="python"),
            "evaluation": evaluation.model_dump(mode="python"),
        },
        budget=Budget(
            deadline_ms=1000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(state_scopes=("session",)),
        trace_id="trace_noncompliant",
    )
    outcome_context = ScopedContext(
        run_id="run_noncompliant",
        task_id="task_noncompliant",
        state_scopes=("session",),
        scope_revisions=(
            ScopeRevisionRef(scope="session", scope_id="sess-rar-1", revision=1),
        ),
    )
    outcome = await RarOutcomeRecorderAgent().execute(outcome_task, outcome_context)
    assert outcome.status == "rejected"
    assert outcome.error is not None
    assert outcome.error.code == "evaluation_noncompliant"
    assert outcome.state_proposals == ()


async def test_rar_outcome_recorder_rejects_invalid_validation_report() -> None:
    supervisor, _, _, _ = _supervisor()
    await _seed_session(supervisor)
    validator_agent = RarResponseValidationAgent()
    assessment = SituationAssessment(
        intervention_required=True,
        situation="direct_answer_request",
        recommended_intervention_id="rar.reflective_questioning",
        policy_reference=f"{RAR_POLICY_ID}@{RAR_POLICY_VERSION}",
        confidence=0.9,
        reasoning_summary="test assessment",
        target_learner_id="learner-1",
    )
    validation_task = TaskContract(
        task_id="task_val",
        workflow_run_id="run_val",
        step_id="validation",
        capability="rar.response_validation",
        capability_version="1.0.0",
        input_contract="rar.validation.in.v1",
        output_contract="rar.validation.out.v1",
        structured_input={
            "session_id": "sess-rar-1",
            "learner_id": "learner-1",
            "learning_objective": "Solve 2x + 3 = 11",
            "intervention_id": "rar.reflective_questioning",
            "assessment": assessment.model_dump(mode="python"),
            "draft_text": "The answer is 4.",
            "answer_keys": ["4"],
        },
        budget=Budget(
            deadline_ms=1000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(),
        trace_id="trace_val",
    )
    context = ScopedContext(run_id="run_val", task_id="task_val", state_scopes=())
    validation_result = await validator_agent.execute(validation_task, context)
    assert validation_result.status == "ok"
    report = ResponseValidationReport.model_validate(
        validation_result.output["report"]
    )
    assert report.valid is False

    outcome_agent = RarOutcomeRecorderAgent()
    outcome_task = TaskContract(
        task_id="task_outcome",
        workflow_run_id="run_outcome",
        step_id="outcome",
        capability="rar.record_outcome",
        capability_version="1.0.0",
        input_contract="rar.outcome.in.v1",
        output_contract="rar.outcome.out.v1",
        structured_input={
            "session_id": "sess-rar-1",
            "learner_id": "learner-1",
            "response_text": "The answer is 4.",
            "intervention_id": "rar.reflective_questioning",
            "decision_id": "poldec_x",
            "validation_report": report.model_dump(mode="python"),
        },
        budget=Budget(
            deadline_ms=1000, max_tokens=1000, max_attempts=1, max_tool_calls=0
        ),
        permitted_scope=PermittedScope(state_scopes=("session",)),
        trace_id="trace_outcome",
    )
    outcome_context = ScopedContext(
        run_id="run_outcome",
        task_id="task_outcome",
        state_scopes=("session",),
        scope_revisions=(
            ScopeRevisionRef(scope="session", scope_id="sess-rar-1", revision=1),
        ),
    )
    outcome_result = await outcome_agent.execute(outcome_task, outcome_context)
    assert outcome_result.status == "rejected"
    assert outcome_result.error is not None
    assert outcome_result.error.code == "validation_failed"
