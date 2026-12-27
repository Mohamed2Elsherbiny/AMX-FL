from __future__ import annotations

import asyncio

import pytest

from amxfl import AMXFL
from amxfl.core.contracts import AgentConfig, AgentError
from amxfl.core.events import Event, EventType
from amxfl.core.registry import AgentRegistry
from amxfl.observability.tracing import InMemoryTraceSink
from tests.helpers import ScriptedModerator, ScriptedTutor, make_agents, make_assessment


def _session(framework: AMXFL, *, session_id: str | None = None):
    return framework.create_session(
        learning_objective="Solve 2x + 3 = 11",
        environment="collaborative",
        participant_ids=("student_01", "student_02"),
        session_id=session_id,
    )


async def _record_events(framework: AMXFL) -> list[EventType]:
    seen: list[EventType] = []

    async def handler(event: Event) -> None:
        seen.append(event.type)

    for event_type in EventType:
        framework.engine.event_bus.subscribe(event_type, handler)
    return seen


@pytest.mark.asyncio
async def test_complete_intervention_lifecycle_trace_events_and_state() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[{"response_text": "What operation would remove the constant term?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.intervention_id == "rar.reflective_questioning"
    assert result.response_text == "What operation would remove the constant term?"
    assert result.validation_report_id is not None
    assert result.failure is None

    stored = await framework.store.get_session(session.session_id)
    assert [turn.role for turn in stored.interaction_history] == ["learner", "tutor"]
    learner = await framework.store.get_learner(session.session_id, "student_01")
    assert learner is not None
    assert learner.observed_response_count == 1
    assert len(learner.assistance_history) == 1

    expected_order = [
        EventType.TURN_RECEIVED,
        EventType.STATE_UPDATED,
        EventType.AGENT_INVOKED,
        EventType.AGENT_COMPLETED,
        EventType.POLICY_EVALUATED,
        EventType.INTERVENTION_SELECTED,
        EventType.AGENT_INVOKED,
        EventType.AGENT_COMPLETED,
        EventType.RESPONSE_VALIDATED,
        EventType.STATE_UPDATED,
        EventType.INTERVENTION_DELIVERED,
    ]
    cursor = -1
    for event_type in expected_order:
        try:
            cursor = events.index(event_type, cursor + 1)
        except ValueError as exc:
            raise AssertionError(
                f"event {event_type} missing or out of order in {events}"
            ) from exc

    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert len(sink.traces) == 1
    trace = sink.traces[0]
    assert trace.outcome_status == "completed"
    assert trace.selected_intervention_id == "rar.reflective_questioning"
    assert trace.validation_report_id == result.validation_report_id
    assert trace.engine_version == "0.2.0"
    assert trace.policy_version == "1.0.0"
    assert trace.taxonomy_version == "1.0.0"
    assert trace.config_hash == framework.engine.config_hash
    kinds = [step.kind for step in trace.steps]
    assert "state" in kinds
    assert "agent" in kinds
    assert "policy" in kinds
    assert "validation" in kinds
    assert "delivery" in kinds
    raw_trace = trace.model_dump_json()
    assert "Can you just give me the answer?" not in raw_trace
    assert "What operation would remove the constant term?" not in raw_trace


@pytest.mark.asyncio
async def test_policy_denial_selects_policy_approved_fallback() -> None:
    moderator, tutor = make_agents(
        moderator_script=[
            make_assessment(
                recommended="rar.misconception_correction",
                misconception_target=None,
            )
        ],
        tutor_script=[{"response_text": "What concept connects both sides of the equation?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Why does this step fail?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.intervention_id == "rar.conceptual_hint"
    assert len(tutor.calls) == 1
    payload = tutor.calls[0][0].payload
    assert payload["intervention"]["intervention_id"] == "rar.conceptual_hint"
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    trace = sink.traces[0]
    policy_steps = [step for step in trace.steps if step.kind == "policy"]
    assert [step.status for step in policy_steps] == ["failed", "ok"]
    assert trace.outcome_status == "completed"


@pytest.mark.asyncio
async def test_no_intervention_short_circuits_without_calling_tutor() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment(required=False, recommended=None)],
        tutor_script=[],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="I think I have the next step.",
    )

    assert result.status == "no_intervention"
    assert result.intervention_id is None
    assert result.response_text is None
    assert result.failure is None
    assert tutor.calls == []
    stored = await framework.store.get_session(session.session_id)
    assert len(stored.interaction_history) == 1
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert sink.traces[0].outcome_status == "no_intervention"


@pytest.mark.asyncio
async def test_retryable_agent_failure_retries_then_succeeds() -> None:
    moderator, tutor = make_agents(
        moderator_script=[
            AgentError(code="agent_timeout", message="temporary timeout", retryable=True),
            make_assessment(),
        ],
        tutor_script=[{"response_text": "What operation would remove the constant?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert len(moderator.calls) == 2
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    recovery_steps = [s for s in sink.traces[0].steps if s.kind == "recovery"]
    assert recovery_steps and "action=retry" in (recovery_steps[0].detail or "")


@pytest.mark.asyncio
async def test_timeout_is_bounded_and_can_retry() -> None:
    moderator, tutor = make_agents(
        moderator_script=["__sleep__", make_assessment()],
        moderator_config=AgentConfig(
            agent_id="test-moderator", version="1.0.0", timeout_s=0.01
        ),
        tutor_script=[{"response_text": "What operation would remove the constant?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert len(moderator.calls) == 2


@pytest.mark.asyncio
async def test_non_retryable_failure_aborts_without_tutor_delivery() -> None:
    moderator, tutor = make_agents(
        moderator_script=[
            AgentError(code="provider_auth_failed", message="invalid API key", retryable=False)
        ],
        tutor_script=[{"response_text": "Should never be called?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "provider_auth_failed"
    assert result.response_text is None
    assert len(moderator.calls) == 1
    assert tutor.calls == []
    stored = await framework.store.get_session(session.session_id)
    assert len(stored.interaction_history) == 1


@pytest.mark.asyncio
async def test_malformed_assessment_is_repaired_before_policy() -> None:
    moderator, tutor = make_agents(
        moderator_script=[{"not": "an assessment"}, make_assessment()],
        tutor_script=[{"response_text": "What operation would remove the constant?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert len(moderator.calls) == 2
    assert moderator.calls[1][0].payload.get("repair_feedback")
    assert events.count(EventType.POLICY_EVALUATED) == 1


@pytest.mark.asyncio
async def test_malformed_assessment_never_reaches_policy_or_delivery() -> None:
    moderator, tutor = make_agents(
        moderator_script=[{"not": "an assessment"}, {"still": "invalid"}],
        tutor_script=[{"response_text": "Should never be called?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "agent_schema_invalid"
    assert events.count(EventType.POLICY_EVALUATED) == 0
    assert tutor.calls == []


@pytest.mark.asyncio
async def test_validation_failure_triggers_policy_approved_fallback() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[
            {"response_text": "The answer is 4, so x equals 4."},
            {"response_text": "What operation would remove the constant term?"},
        ],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.intervention_id == "rar.conceptual_hint"
    assert len(tutor.calls) == 2
    assert (
        tutor.calls[0][0].payload["intervention"]["intervention_id"]
        == "rar.reflective_questioning"
    )
    assert (
        tutor.calls[1][0].payload["intervention"]["intervention_id"]
        == "rar.conceptual_hint"
    )
    assert events.count(EventType.RESPONSE_REJECTED) == 1
    assert events.count(EventType.INTERVENTION_DELIVERED) == 1


@pytest.mark.asyncio
async def test_exhausted_validation_fallback_holds_without_delivery() -> None:
    leaky = {"response_text": "The answer is 4. Can you check?"}
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[leaky, leaky, leaky],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "held"
    assert result.response_text is None
    assert result.failure is not None
    assert result.failure.code == "response_validation_failed"
    assert len(tutor.calls) == 3
    intervention_ids = [
        call[0].payload["intervention"]["intervention_id"] for call in tutor.calls
    ]
    assert intervention_ids == [
        "rar.reflective_questioning",
        "rar.conceptual_hint",
        "rar.guided_explanation",
    ]
    stored = await framework.store.get_session(session.session_id)
    assert len(stored.interaction_history) == 1
    assert events.count(EventType.INTERVENTION_DELIVERED) == 0
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert sink.traces[0].outcome_status == "held"


@pytest.mark.asyncio
async def test_missing_tutor_role_returns_explicit_failure() -> None:
    moderator = ScriptedModerator(script=[make_assessment()])
    registry = AgentRegistry()
    registry.register(moderator)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "role_resolution_error"
    assert result.response_text is None
    stored = await framework.store.get_session(session.session_id)
    assert len(stored.interaction_history) == 1


@pytest.mark.asyncio
async def test_concurrent_sessions_are_isolated() -> None:
    moderator = ScriptedModerator(default=lambda request, context: make_assessment())
    tutor = ScriptedTutor(
        default=lambda request, context: {
            "response_text": f"What step comes next in {request.session_id}?"
        }
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    session_a = await _session(framework, session_id="sess_a")
    session_b = await _session(framework, session_id="sess_b")

    result_a, result_b = await asyncio.gather(
        session_a.process(
            learner_id="student_01",
            message="Help?",
            answer_keys=("999",),
        ),
        session_b.process(
            learner_id="student_02",
            message="Help?",
            answer_keys=("999",),
        ),
    )

    assert result_a.status == result_b.status == "delivered"
    assert result_a.response_text is not None
    assert result_b.response_text is not None
    assert "sess_a" in result_a.response_text
    assert "sess_b" not in result_a.response_text
    assert "sess_b" in result_b.response_text
    assert "sess_a" not in result_b.response_text

    history_a = (await framework.store.get_session("sess_a")).interaction_history
    history_b = (await framework.store.get_session("sess_b")).interaction_history
    assert len(history_a) == len(history_b) == 2
    assert history_a[0].speaker_id == "student_01"
    assert history_b[0].speaker_id == "student_02"
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert {trace.session_id for trace in sink.traces} == {"sess_a", "sess_b"}
