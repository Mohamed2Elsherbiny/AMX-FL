from __future__ import annotations

import pytest
from pydantic import ValidationError

from amxfl.coordination import (
    AgentResult,
    Budget,
    CapabilityDescriptor,
    ContractCatalog,
    ContractValidationError,
    FailureInfo,
    HandoffRecord,
    HandoffValidator,
    PermittedScope,
    StateChangeProposal,
    TaskContract,
)
from amxfl.core.contracts import Provenance
from amxfl.state.views import ScopedContextBuilder
from tests.v3.support.models import TextInput, TextOutput


def _task(**overrides):
    data = {
        "workflow_run_id": "run_1",
        "step_id": "step_1",
        "capability": "draft",
        "capability_version": "1.0.0",
        "input_contract": "text.in.v1",
        "output_contract": "text.out.v1",
        "structured_input": {"text": "hello"},
        "budget": Budget(deadline_ms=1000, max_tokens=100, max_attempts=1, max_tool_calls=1),
        "permitted_scope": PermittedScope(state_scopes=("session",)),
        "trace_id": "trace_1",
    }
    data.update(overrides)
    return TaskContract(**data)


def _descriptor(scope: PermittedScope | None = None) -> CapabilityDescriptor:
    return CapabilityDescriptor(
        capability_id="draft",
        capability_version="1.0.0",
        input_contract="text.in.v1",
        output_contract="text.out.v1",
        permitted_scope=scope or PermittedScope(state_scopes=("session",)),
    )


def test_task_contract_is_strict_and_requires_ok_status() -> None:
    task = _task()
    assert task.schema_version == "1.0.0"
    with pytest.raises(ValidationError):
        task.step_id = "mutated"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        _task(allowed_statuses=("failed",))
    with pytest.raises(ValidationError):
        _task(unknown_field=True)


def test_validator_checks_inputs_scope_budget_and_contracts() -> None:
    catalog = ContractCatalog()
    catalog.register_input("text.in.v1", TextInput)
    catalog.register_output("text.out.v1", TextOutput)
    validator = HandoffValidator(catalog)
    descriptor = _descriptor()

    normalized = validator.validate_task(_task(), descriptor)
    assert normalized == {"text": "hello"}

    with pytest.raises(ContractValidationError):
        validator.validate_task(_task(structured_input={"text": 7}), descriptor)
    with pytest.raises(ContractValidationError):
        validator.validate_task(
            _task(permitted_scope=PermittedScope(state_scopes=("session", "learner"))),
            descriptor,
        )
    with pytest.raises(ContractValidationError):
        validator.validate_task(_task(output_contract="missing.out"), descriptor)

    with pytest.raises(ContractValidationError):
        validator.validate_scope_narrowing(
            PermittedScope(actions=("notify",)),
            PermittedScope(actions=()),
        )
    with pytest.raises(ContractValidationError):
        validator.validate_budget_within(
            Budget(deadline_ms=5000),
            Budget(deadline_ms=1000),
        )


def test_result_status_consistency_and_scope_checks() -> None:
    catalog = ContractCatalog()
    catalog.register_input("text.in.v1", TextInput)
    catalog.register_output("text.out.v1", TextOutput)
    validator = HandoffValidator(catalog)
    task = _task(
        permitted_scope=PermittedScope(state_scopes=("session",)),
    )
    descriptor = _descriptor()

    with pytest.raises(ValidationError):
        AgentResult(
            task_id=task.task_id,
            attempt=1,
            agent_id="a1",
            status="ok",
            error=FailureInfo(code="x", message="bad"),
        )
    with pytest.raises(ValidationError):
        AgentResult(
            task_id=task.task_id,
            attempt=1,
            agent_id="a1",
            status="failed",
        )
    with pytest.raises(ValidationError):
        HandoffRecord(
            run_id="run_1",
            task_id=task.task_id,
            step_id="step_1",
            capability="draft",
            capability_version="1.0.0",
            attempt=1,
            contract_validated=False,
            result_validated=True,
        )

    ok = AgentResult(
        task_id=task.task_id,
        attempt=1,
        agent_id="a1",
        status="ok",
        output={"text": "hi"},
    )
    validated = validator.validate_result(
        task, agent_id="a1", descriptor=descriptor, result=ok
    )
    assert validated.output == {"text": "hi"}

    bad_output = ok.model_copy(update={"output": {"text": 123}})
    with pytest.raises(ContractValidationError):
        validator.validate_result(
            task, agent_id="a1", descriptor=descriptor, result=bad_output
        )

    wrong_agent = ok.model_copy(update={"agent_id": "other"})
    with pytest.raises(ContractValidationError):
        validator.validate_result(
            task, agent_id="a1", descriptor=descriptor, result=wrong_agent
        )

    proposal = StateChangeProposal(
        task_id=task.task_id,
        scope="learner",
        expected_revision=0,
        changes={"x": 1},
        provenance=Provenance(kind="inferred", source="agent", method="test"),
    )
    proposal_result = AgentResult(
        task_id=task.task_id,
        attempt=1,
        agent_id="a1",
        status="ok",
        output={"text": "hi"},
        state_proposals=(proposal,),
    )
    with pytest.raises(ContractValidationError):
        validator.validate_result(
            task,
            agent_id="a1",
            descriptor=descriptor.model_copy(update={"side_effect_class": "state_proposal"}),
            result=proposal_result,
        )

    failed = AgentResult(
        task_id=task.task_id,
        attempt=1,
        agent_id="a1",
        status="failed",
        error=FailureInfo(code="mock_failure", message="nope"),
    )
    assert validator.validate_result(
        task, agent_id="a1", descriptor=descriptor, result=failed
    ).status == "failed"


def test_scoped_context_filters_scopes_and_copies_values() -> None:
    task = _task(permitted_scope=PermittedScope(state_scopes=("session",)))
    available = {
        "session": {"history": ["turn-1"]},
        "learner": {"pii": "secret"},
    }
    context = ScopedContextBuilder().build(
        run_id="run_1", task=task, available=available
    )
    assert context.state_scopes == ("session",)
    assert context.get("session", "history") == ["turn-1"]
    assert context.get("learner", "pii") is None
    assert not context.has_scope("learner")

    # Mutating the view's copied value cannot mutate the source state.
    copied = context.get("session", "history")
    copied.append("mutated")
    assert available["session"]["history"] == ["turn-1"]
