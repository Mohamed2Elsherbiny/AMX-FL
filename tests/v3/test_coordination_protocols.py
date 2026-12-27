from __future__ import annotations

import asyncio

import pytest

from amxfl.coordination import (
    Budget,
    ConditionEvaluationError,
    InvalidWorkflowError,
    OutputCondition,
    PermittedScope,
    StepOutputRef,
    StepSpec,
    TraceEventType,
    evaluate_condition,
)
from tests.v3.support import ScriptedAgent, make_descriptor
from tests.v3.support.harness import make_runtime
from tests.v3.support.mock_agents import action_result, failed_result

SCOPE = PermittedScope(state_scopes=("session",), actions=("notify",))
BUDGET = Budget(deadline_ms=5000, max_tokens=1000, max_attempts=1, max_tool_calls=2)


def _spec(
    step_id: str,
    capability: str,
    *,
    text: str = "hello",
    input_contract: str = "text.in.v1",
    output_contract: str = "text.out.v1",
    scope: PermittedScope = SCOPE,
    budget: Budget = BUDGET,
    input_refs: dict | None = None,
    explicit_agent_id: str | None = None,
    structured_input: dict | None = None,
) -> StepSpec:
    return StepSpec(
        step_id=step_id,
        capability=capability,
        capability_version="1.0.0",
        input_contract=input_contract,
        output_contract=output_contract,
        structured_input=structured_input if structured_input is not None else {"text": text},
        input_refs=input_refs or {},
        budget=budget,
        permitted_scope=scope,
        explicit_agent_id=explicit_agent_id,
    )


def _agent(
    agent_id: str,
    capability: str,
    *,
    input_contract: str = "text.in.v1",
    output_contract: str = "text.out.v1",
    scope: PermittedScope = SCOPE,
    **kwargs,
) -> ScriptedAgent:
    return ScriptedAgent(
        agent_id=agent_id,
        descriptor=make_descriptor(
            capability,
            input_contract=input_contract,
            output_contract=output_contract,
            permitted_scope=scope,
        ),
        **kwargs,
    )


async def test_sequential_protocol_binds_prior_output_and_traces_handoffs() -> None:
    _, registry, manager = make_runtime()
    first = _agent("first", "draft", handler=lambda task, ctx: {"text": task.structured_input["text"].upper()})
    second = _agent(
        "second",
        "refine",
        input_contract="stage.in.v1",
        handler=lambda task, ctx: {"text": task.structured_input["previous_text"] + "!"},
    )
    registry.register(first)
    registry.register(second)

    result = await manager.run_sequential(
        steps=[
            _spec("draft", "draft", text="hello"),
            _spec(
                "refine",
                "refine",
                input_contract="stage.in.v1",
                input_refs={"previous_text": StepOutputRef(step_id="draft", field="text")},
            ),
        ],
        budget=BUDGET,
        permitted_scope=SCOPE,
        context_values={
            "session": {"history": ["turn-1"]},
            "learner": {"pii": "secret"},
        },
    )

    assert result.status == "completed"
    assert result.output == {"text": "HELLO!"}
    assert [item.agent_id for item in result.task_results] == ["first", "second"]
    assert all(handoff.contract_validated and handoff.result_validated for handoff in result.handoffs)
    assert [event.seq for event in result.trace.events] == list(
        range(1, len(result.trace.events) + 1)
    )
    event_types = [event.event_type for event in result.trace.events]
    assert event_types[0] == TraceEventType.RUN_STARTED
    assert event_types[-1] == TraceEventType.RUN_COMPLETED
    assert event_types.count(TraceEventType.HANDOFF_VALIDATED) == 2
    assert event_types.count(TraceEventType.STEP_COMPLETED) == 2

    # Agents receive only task-scoped read views; the undeclared learner scope is excluded.
    _, context = first.calls[0]
    assert context.state_scopes == ("session",)
    assert context.get("session", "history") == ["turn-1"]
    assert context.get("learner", "pii") is None


async def test_sequential_protocol_fails_closed_on_missing_input_binding() -> None:
    _, registry, manager = make_runtime()
    agent = _agent("draft", "draft")
    registry.register(agent)

    result = await manager.run_sequential(
        steps=[
            _spec(
                "refine",
                "draft",
                structured_input={},
                input_refs={"text": StepOutputRef(step_id="missing", field="text")},
            )
        ],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )

    assert result.status == "failed"
    assert result.failure is not None and result.failure.code == "input_binding_failed"
    assert agent.call_count == 0
    assert result.trace.events[-1].event_type == TraceEventType.RUN_FAILED


async def test_parallel_protocol_runs_branches_concurrently_and_aggregates() -> None:
    _, registry, manager = make_runtime()
    both_started = asyncio.Event()
    started = 0

    async def branch_handler(task, ctx):
        nonlocal started
        started += 1
        if started == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=1)
        return {"text": task.structured_input["text"]}

    left = _agent("left", "left", handler=branch_handler)
    right = _agent("right", "right", handler=branch_handler)
    aggregator = _agent(
        "agg",
        "aggregate",
        input_contract="aggregate.in.v1",
        handler=lambda task, ctx: {
            "text": f"{task.structured_input['branches']['left']['text']}+"
            f"{task.structured_input['branches']['right']['text']}"
        },
    )
    registry.register(left)
    registry.register(right)
    registry.register(aggregator)

    result = await manager.run_parallel(
        steps=[
            _spec("left", "left", text="L"),
            _spec("right", "right", text="R"),
        ],
        aggregator=_spec(
            "agg",
            "aggregate",
            input_contract="aggregate.in.v1",
            structured_input={},
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )

    assert result.status == "completed"
    assert result.output == {"text": "L+R"}
    assert [item.agent_id for item in result.task_results] == ["left", "right", "agg"]
    assert aggregator.call_count == 1
    types = [event.event_type for event in result.trace.events]
    assert types.count(TraceEventType.STEP_COMPLETED) == 3
    assert types[-1] == TraceEventType.RUN_COMPLETED


async def test_parallel_protocol_reports_branch_failure_and_skips_aggregator() -> None:
    _, registry, manager = make_runtime()

    async def failing_branch(task, ctx):
        return failed_result("bad", task, code="branch_error", message="nope")

    bad = ScriptedAgent(
        agent_id="bad",
        descriptor=make_descriptor(
            "bad",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=SCOPE,
        ),
        handler=failing_branch,
    )
    good = _agent("good", "good")
    aggregator = _agent("agg", "agg", input_contract="aggregate.in.v1")
    registry.register(bad)
    registry.register(good)
    registry.register(aggregator)

    result = await manager.run_parallel(
        steps=[_spec("bad", "bad"), _spec("good", "good")],
        aggregator=_spec("agg", "agg", input_contract="aggregate.in.v1", structured_input={}),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )

    assert result.status == "failed"
    assert result.failure is not None and result.failure.code == "branch_error"
    assert aggregator.call_count == 0
    assert TraceEventType.STEP_FAILED in [event.event_type for event in result.trace.events]


async def test_conditional_escalation_skips_when_not_triggered() -> None:
    _, registry, manager = make_runtime()
    primary = _agent(
        "primary",
        "answer",
        output_contract="escalation.out.v1",
        handler=lambda task, ctx: {"text": "confident", "confidence": 0.9},
    )
    escalation = _agent(
        "specialist",
        "escalate",
        input_contract="escalation.in.v1",
        output_contract="escalation.out.v1",
        handler=lambda task, ctx: {"text": "specialist"},
    )
    registry.register(primary)
    registry.register(escalation)

    result = await manager.run_conditional_escalation(
        primary=_spec(
            "answer",
            "answer",
            output_contract="escalation.out.v1",
            structured_input={"text": "question"},
        ),
        escalation=_spec(
            "specialist",
            "escalate",
            input_contract="escalation.in.v1",
            output_contract="escalation.out.v1",
            structured_input={"question": "q"},
        ),
        condition=OutputCondition(field="confidence", operator="lt", value=0.5),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )

    assert result.status == "completed"
    assert result.output == {
        "text": "confident",
        "confidence": 0.9,
        "needs_specialist": False,
    }
    assert escalation.call_count == 0
    assert TraceEventType.ESCALATION_SKIPPED in [event.event_type for event in result.trace.events]


async def test_conditional_escalation_invokes_specialist_when_triggered() -> None:
    _, registry, manager = make_runtime()
    primary = _agent(
        "primary",
        "answer",
        output_contract="escalation.out.v1",
        handler=lambda task, ctx: {"text": "unsure", "confidence": 0.2},
    )
    escalation = _agent(
        "specialist",
        "escalate",
        input_contract="escalation.in.v1",
        output_contract="escalation.out.v1",
        handler=lambda task, ctx: {
            "text": f"specialist:{task.structured_input['text']}",
            "confidence": 1.0,
        },
    )
    registry.register(primary)
    registry.register(escalation)

    result = await manager.run_conditional_escalation(
        primary=_spec(
            "answer",
            "answer",
            output_contract="escalation.out.v1",
            structured_input={"text": "question"},
        ),
        escalation=_spec(
            "specialist",
            "escalate",
            input_contract="escalation.in.v1",
            output_contract="escalation.out.v1",
            structured_input={"question": "q"},
            input_refs={"text": StepOutputRef(step_id="answer", field="text")},
        ),
        condition=OutputCondition(field="confidence", operator="lt", value=0.5),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )

    assert result.status == "completed"
    assert result.output["text"] == "specialist:unsure"
    assert escalation.call_count == 1

    primary_task = primary.calls[0][0]
    specialist_task = escalation.calls[0][0]
    assert specialist_task.parent_task_id == primary_task.task_id
    assert TraceEventType.ESCALATION_TRIGGERED in [e.event_type for e in result.trace.events]


async def test_review_protocol_revises_until_accepted() -> None:
    _, registry, manager = make_runtime()
    attempts = 0

    def produce(task, ctx):
        nonlocal attempts
        attempts += 1
        previous = task.structured_input.get("previous_output")
        feedback = task.structured_input.get("review_feedback")
        text = task.structured_input["text"]
        if previous is not None:
            text = f"{previous['text']}+revised"
        if feedback:
            text += f"({feedback})"
        return {"text": text}

    producer = _agent("producer", "produce", input_contract="review_producer.in.v1", handler=produce)

    def review(task, ctx):
        cycle = task.structured_input["cycle"]
        return {
            "verdict": "accept" if cycle == 1 else "revise",
            "feedback": "add detail",
        }

    reviewer = _agent("reviewer", "review", input_contract="review.in.v1", output_contract="review.out.v1", handler=review)
    validator = _agent(
        "validator",
        "validate",
        input_contract="validator.in.v1",
        output_contract="text.out.v1",
        handler=lambda task, ctx: {"text": "validated:" + task.structured_input["producer_output"]["text"]},
    )
    registry.register(producer)
    registry.register(reviewer)
    registry.register(validator)

    result = await manager.run_review_verification(
        producer=_spec(
            "produce",
            "produce",
            input_contract="review_producer.in.v1",
            structured_input={"text": "draft"},
        ),
        reviewer=_spec(
            "review",
            "review",
            input_contract="review.in.v1",
            output_contract="review.out.v1",
            structured_input={},
        ),
        validator=_spec(
            "validate",
            "validate",
            input_contract="validator.in.v1",
            structured_input={},
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
        max_cycles=2,
    )

    assert result.status == "completed"
    assert attempts == 2
    assert result.output == {"text": "validated:draft+revised(add detail)"}
    review_events = [
        event for event in result.trace.events if event.event_type == TraceEventType.REVIEW_CYCLE
    ]
    assert [event.detail for event in review_events] == [
        "cycle=0; verdict=revise",
        "cycle=1; verdict=accept",
    ]


async def test_review_protocol_holds_at_cycle_limit_and_rejects_on_reject() -> None:
    _, registry, manager = make_runtime()
    producer = _agent(
        "producer",
        "produce",
        input_contract="review_producer.in.v1",
        handler=lambda task, ctx: {"text": task.structured_input["text"]},
    )
    revise_reviewer = _agent(
        "revise",
        "review",
        input_contract="review.in.v1",
        output_contract="review.out.v1",
        handler=lambda task, ctx: {"verdict": "revise", "feedback": "not yet"},
    )
    reject_reviewer = _agent(
        "reject",
        "review",
        input_contract="review.in.v1",
        output_contract="review.out.v1",
        handler=lambda task, ctx: {"verdict": "reject", "feedback": "incorrect"},
    )
    registry.register(producer)
    registry.register(revise_reviewer)
    registry.register(reject_reviewer)

    held = await manager.run_review_verification(
        producer=_spec(
            "produce",
            "produce",
            input_contract="review_producer.in.v1",
            structured_input={"text": "draft"},
        ),
        reviewer=_spec(
            "review",
            "review",
            input_contract="review.in.v1",
            output_contract="review.out.v1",
            structured_input={},
            explicit_agent_id="revise",
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
        max_cycles=1,
    )
    assert held.status == "held"
    assert held.failure is not None and held.failure.code == "review_cycle_limit"

    rejected = await manager.run_review_verification(
        producer=_spec(
            "produce",
            "produce",
            input_contract="review_producer.in.v1",
            structured_input={"text": "draft"},
        ),
        reviewer=_spec(
            "review",
            "review",
            input_contract="review.in.v1",
            output_contract="review.out.v1",
            structured_input={},
            explicit_agent_id="reject",
        ),
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert rejected.status == "rejected"
    assert rejected.failure is not None and rejected.failure.code == "review_rejected"


async def test_handoff_rejects_scope_and_budget_escalation_before_agent_runs() -> None:
    _, registry, manager = make_runtime()
    agent = _agent(
        "draft",
        "draft",
        scope=PermittedScope(state_scopes=("session", "learner"), actions=("notify",)),
    )
    registry.register(agent)

    over_scope = await manager.run_sequential(
        steps=[
            _spec(
                "draft",
                "draft",
                scope=PermittedScope(state_scopes=("session", "learner")),
            )
        ],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert over_scope.status == "failed"
    assert over_scope.failure is not None
    assert over_scope.failure.code == "contract_validation_error"
    assert agent.call_count == 0
    assert over_scope.handoffs[0].contract_validated is False

    over_budget = await manager.run_sequential(
        steps=[
            _spec(
                "draft",
                "draft",
                budget=Budget(deadline_ms=9000),
            )
        ],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert over_budget.status == "failed"
    assert over_budget.failure is not None
    assert over_budget.failure.code == "contract_validation_error"
    assert agent.call_count == 0


async def test_result_validation_rejects_invalid_output_and_unpermitted_action() -> None:
    _, registry, manager = make_runtime()
    bad_output = _agent("bad_output", "draft", script=[{"text": 42}])
    bad_action = _agent(
        "bad_action",
        "act",
        script=[],
        handler=lambda task, ctx: action_result(
            "bad_action", task, "send_email"
        ),
    )
    # The action agent must declare an action-capable side-effect class.
    bad_action.descriptor = bad_action.descriptor.model_copy(
        update={"side_effect_class": "external_idempotent"}
    )
    registry.register(bad_output)
    registry.register(bad_action)

    invalid = await manager.run_sequential(
        steps=[_spec("draft", "draft")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert invalid.status == "failed"
    assert invalid.failure is not None
    assert invalid.failure.code == "contract_validation_error"
    assert invalid.handoffs[0].result_validated is False
    assert TraceEventType.RESULT_REJECTED in [e.event_type for e in invalid.trace.events]

    over_action = await manager.run_sequential(
        steps=[_spec("act", "act")],
        budget=BUDGET,
        permitted_scope=PermittedScope(state_scopes=("session",), actions=("notify",)),
    )
    assert over_action.status == "failed"
    assert over_action.failure is not None
    assert over_action.failure.code == "contract_validation_error"
    assert TraceEventType.RESULT_REJECTED in [e.event_type for e in over_action.trace.events]


async def test_agent_exception_and_unregistered_capability_fail_closed() -> None:
    _, registry, manager = make_runtime()
    exploding = _agent("boom", "draft", script=[RuntimeError("secret learner text")])
    registry.register(exploding)

    crashed = await manager.run_sequential(
        steps=[_spec("draft", "draft")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert crashed.status == "failed"
    assert crashed.failure is not None and crashed.failure.code == "agent_exception"
    assert "secret learner text" not in (crashed.failure.message or "")
    assert TraceEventType.AGENT_FAILED in [e.event_type for e in crashed.trace.events]

    missing = await manager.run_sequential(
        steps=[_spec("other", "not_registered")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert missing.status == "failed"
    assert missing.failure is not None and missing.failure.code == "capability_not_found"
    assert missing.handoffs[0].contract_validated is False


async def test_duplicate_step_ids_and_invalid_review_cycle_limits_are_rejected() -> None:
    _, registry, manager = make_runtime()
    agent = _agent("draft", "draft")
    registry.register(agent)

    with pytest.raises(InvalidWorkflowError):
        await manager.run_sequential(
            steps=[_spec("same", "draft"), _spec("same", "draft", text="again")],
            budget=BUDGET,
            permitted_scope=SCOPE,
        )
    assert agent.call_count == 0

    with pytest.raises(InvalidWorkflowError):
        await manager.run_review_verification(
            producer=_spec(
                "produce",
                "draft",
                input_contract="review_producer.in.v1",
                structured_input={"text": "draft"},
            ),
            reviewer=_spec("review", "draft", input_contract="review.in.v1"),
            budget=BUDGET,
            permitted_scope=SCOPE,
            max_cycles=0,
        )


def test_condition_evaluation_is_deterministic_and_fail_closed() -> None:
    assert evaluate_condition(OutputCondition(field="score", operator="gte", value=0.8), {"score": 0.9})
    assert not evaluate_condition(
        OutputCondition(field="verdict", operator="in", value=["revise", "reject"]),
        {"verdict": "accept"},
    )
    with pytest.raises(ConditionEvaluationError):
        evaluate_condition(OutputCondition(field="missing", operator="truthy"), {})
    with pytest.raises(ConditionEvaluationError):
        evaluate_condition(OutputCondition(field="score", operator="gt", value=1), {"score": "high"})
