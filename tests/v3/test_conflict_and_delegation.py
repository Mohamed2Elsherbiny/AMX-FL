from __future__ import annotations

import pytest
from pydantic import ValidationError

from amxfl.coordination import (
    AgentResult,
    Budget,
    ConflictPolicy,
    ConflictRecord,
    ContractCatalog,
    DelegationContract,
    EnvelopeDeduplicator,
    HandoffValidator,
    PermittedScope,
    TraceEventType,
)
from tests.v3.support import ConflictAgent, make_descriptor
from tests.v3.support.harness import make_runtime
from tests.v3.test_coordination_protocols import BUDGET, SCOPE, _spec

DESCRIPTOR_SCOPE = PermittedScope(state_scopes=("session",), actions=("notify",))


def _branch(agent_id: str, capability: str, value: str) -> ConflictAgent:
    return ConflictAgent(
        agent_id=agent_id,
        descriptor=make_descriptor(
            capability,
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=DESCRIPTOR_SCOPE,
        ),
        value=value,
        field="text",
    )


async def test_priority_conflict_policy_selects_declared_branch_and_records_decision() -> None:
    _, registry, manager = make_runtime()
    a = _branch("a", "a", "approve")
    b = _branch("b", "b", "reject")
    registry.register(a)
    registry.register(b)

    result = await manager.run_parallel(
        steps=[_spec("a", "a"), _spec("b", "b")],
        conflict_policy=ConflictPolicy(
            policy_id="priority_v1",
            policy_version="1.2.0",
            kind="priority",
            decision_field="text",
            priority_step_ids=("b", "a"),
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )

    assert result.status == "completed"
    assert result.output == {"text": "reject"}
    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert conflict.resolved is True
    assert conflict.selected_step_id == "b"
    assert conflict.policy_id == "priority_v1"
    assert conflict.policy_version == "1.2.0"
    assert set(conflict.branch_output_hashes) == {"a", "b"}
    assert set(conflict.observed_value_hashes) == {"a", "b"}
    assert conflict.observed_value_hashes["a"] != conflict.observed_value_hashes["b"]
    assert TraceEventType.CONFLICT_RESOLVED in [e.event_type for e in result.trace.events]


async def test_quorum_conflict_policy_resolves_or_holds_deterministically() -> None:
    _, registry, manager = make_runtime()
    for step_id, value in (("a", "yes"), ("b", "no"), ("c", "yes")):
        registry.register(_branch(step_id, step_id, value))

    resolved = await manager.run_parallel(
        steps=[_spec("a", "a"), _spec("b", "b"), _spec("c", "c")],
        conflict_policy=ConflictPolicy(
            policy_id="quorum_v1",
            kind="quorum",
            decision_field="text",
            quorum=2,
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert resolved.status == "completed"
    assert resolved.output == {"text": "yes"}
    assert resolved.conflicts[0].selected_step_id == "a"

    _, registry2, manager2 = make_runtime()
    for step_id, value in (("a", "yes"), ("b", "no"), ("c", "maybe")):
        registry2.register(_branch(step_id, step_id, value))
    held = await manager2.run_parallel(
        steps=[_spec("a", "a"), _spec("b", "b"), _spec("c", "c")],
        conflict_policy=ConflictPolicy(
            policy_id="quorum_v1",
            kind="quorum",
            decision_field="text",
            quorum=2,
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert held.status == "held"
    assert held.output is None
    assert held.failure is not None and held.failure.code == "conflict_unresolved"
    assert held.conflicts[0].resolved is False
    assert held.conflicts[0].selected_step_id is None
    assert TraceEventType.CONFLICT_UNRESOLVED in [e.event_type for e in held.trace.events]


async def test_unanimous_conflict_policy_holds_when_values_differ() -> None:
    _, registry, manager = make_runtime()
    registry.register(_branch("a", "a", "yes"))
    registry.register(_branch("b", "b", "no"))

    result = await manager.run_parallel(
        steps=[_spec("a", "a"), _spec("b", "b")],
        conflict_policy=ConflictPolicy(
            policy_id="unanimous_v1",
            kind="unanimous",
            decision_field="text",
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert result.status == "held"
    assert result.failure is not None and result.failure.code == "conflict_unresolved"


async def test_conflict_resolution_passes_selected_branch_to_aggregator() -> None:
    _, registry, manager = make_runtime()
    registry.register(_branch("a", "a", "yes"))
    registry.register(_branch("b", "b", "no"))

    def aggregate(task, context):
        selected = task.structured_input["selected_step_id"]
        branches = task.structured_input["branches"]
        return {"text": f"{selected}:{branches[selected]['text']}"}

    from tests.v3.support import ScriptedAgent

    aggregator = ScriptedAgent(
        agent_id="agg",
        descriptor=make_descriptor(
            "agg",
            input_contract="aggregate.in.v1",
            output_contract="text.out.v1",
            permitted_scope=DESCRIPTOR_SCOPE,
        ),
        handler=aggregate,
    )
    registry.register(aggregator)

    result = await manager.run_parallel(
        steps=[_spec("a", "a"), _spec("b", "b")],
        aggregator=_spec(
            "agg",
            "agg",
            input_contract="aggregate.in.v1",
            structured_input={},
        ),
        conflict_policy=ConflictPolicy(
            policy_id="priority_v1",
            kind="priority",
            decision_field="text",
            priority_step_ids=("b", "a"),
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert result.status == "completed"
    assert result.output == {"text": "b:no"}
    assert result.conflicts[0].selected_step_id == "b"


async def test_conflict_policy_missing_decision_field_fails_closed() -> None:
    _, registry, manager = make_runtime()
    registry.register(_branch("a", "a", "yes"))
    registry.register(_branch("b", "b", "no"))

    result = await manager.run_parallel(
        steps=[_spec("a", "a"), _spec("b", "b")],
        conflict_policy=ConflictPolicy(
            policy_id="missing_field_v1",
            kind="unanimous",
            decision_field="verdict",
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert result.status == "failed"
    assert result.failure is not None and result.failure.code == "condition_evaluation_failed"
    assert result.conflicts == ()


def test_conflict_policy_validation_and_record_consistency() -> None:
    with pytest.raises(ValidationError):
        ConflictPolicy(kind="priority", decision_field="text")
    with pytest.raises(ValidationError):
        ConflictPolicy(kind="quorum", decision_field="text")
    with pytest.raises(ValidationError):
        ConflictPolicy(kind="unanimous", decision_field="text", quorum=2)
    with pytest.raises(ValidationError):
        ConflictPolicy(
            kind="priority",
            decision_field="text",
            priority_step_ids=("a", "a"),
        )
    with pytest.raises(ValidationError):
        ConflictRecord(
            run_id="run",
            policy_id="p",
            policy_version="1",
            kind="priority",
            decision_field="text",
            resolved=True,
            selected_step_id=None,
            reason="bad",
        )


def _delegation(**overrides) -> DelegationContract:
    data = {
        "parent_run_id": "run_1",
        "parent_task_id": "task_1",
        "parent_step_id": "step_1",
        "workflow_id": "subworkflow",
        "workflow_version": "1.0.0",
        "input_contract": "text.in.v1",
        "output_contract": "text.out.v1",
        "budget": Budget(deadline_ms=500, max_tokens=100, max_attempts=1, max_tool_calls=0),
        "permitted_scope": PermittedScope(state_scopes=("session",)),
        "trace_id": "trace_1",
    }
    data.update(overrides)
    return DelegationContract(**data)


def test_delegation_contract_enforces_single_level_and_narrowing() -> None:
    validator = HandoffValidator(catalog=ContractCatalog())
    parent_budget = Budget(deadline_ms=1000, max_tokens=200, max_attempts=1, max_tool_calls=0)
    parent_scope = PermittedScope(state_scopes=("session", "learner"))

    validator.validate_delegation(
        _delegation(),
        parent_budget=parent_budget,
        parent_scope=parent_scope,
    )

    with pytest.raises(ValidationError):
        _delegation(delegation_depth=2)
    with pytest.raises(Exception) as exc_info:
        validator.validate_delegation(
            _delegation(),
            parent_budget=parent_budget,
            parent_scope=parent_scope,
            parent_depth=1,
        )
    assert getattr(exc_info.value, "code", None) == "contract_validation_error"
    with pytest.raises(Exception) as exc_info:
        validator.validate_delegation(
            _delegation(budget=Budget(deadline_ms=2000)),
            parent_budget=parent_budget,
            parent_scope=parent_scope,
        )
    assert getattr(exc_info.value, "code", None) == "contract_validation_error"
    with pytest.raises(Exception) as exc_info:
        validator.validate_delegation(
            _delegation(permitted_scope=PermittedScope(state_scopes=("session", "environment"))),
            parent_budget=parent_budget,
            parent_scope=parent_scope,
        )
    assert getattr(exc_info.value, "code", None) == "contract_validation_error"


def test_envelope_deduplicator_accepts_detects_duplicate_and_conflict() -> None:
    guard = EnvelopeDeduplicator()
    result = AgentResult(
        task_id="task_1",
        attempt=1,
        agent_id="a1",
        status="ok",
        output={"text": "one"},
    )
    assert guard.classify(run_id="run_1", task_id="task_1", attempt=1, result=result) == "accepted"
    assert guard.classify(run_id="run_1", task_id="task_1", attempt=1, result=result) == "duplicate"

    conflicting = result.model_copy(update={"output": {"text": "two"}})
    assert (
        guard.classify(run_id="run_1", task_id="task_1", attempt=1, result=conflicting)
        == "conflict"
    )
    assert guard.classify(run_id="run_1", task_id="task_1", attempt=2, result=conflicting) == "accepted"

    guard.reset()
    assert guard.classify(run_id="run_1", task_id="task_1", attempt=1, result=result) == "accepted"
