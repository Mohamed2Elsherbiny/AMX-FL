from __future__ import annotations

import asyncio

import pytest

from amxfl import AMXFL, EquityMonitor, EngineConfig
from amxfl.core.contracts import AgentConfig, AgentError, new_id
from amxfl.core.events import Event, EventType
from amxfl.core.registry import AgentRegistry
from amxfl.knowledge import (
    EvidenceRetriever,
    InMemoryKnowledgeSource,
    KnowledgeDocument,
    RetrievalQuery,
    RetrievalResult,
    Retriever,
)
from amxfl.observability.tracing import InMemoryTraceSink
from tests.helpers import (
    ScriptedEquityMonitor,
    ScriptedEvaluator,
    ScriptedModerator,
    ScriptedTutor,
    make_agents,
    make_assessment,
    make_evaluation,
)


async def _record_events(framework: AMXFL) -> list[EventType]:
    seen: list[EventType] = []

    async def handler(event: Event) -> None:
        seen.append(event.type)

    for event_type in EventType:
        framework.engine.event_bus.subscribe(event_type, handler)
    return seen


def _session(framework: AMXFL, *, session_id: str | None = None):
    return framework.create_session(
        learning_objective="Solve 2x + 3 = 11",
        environment="collaborative",
        participant_ids=("student_01", "student_02"),
        session_id=session_id,
    )


def _retriever() -> EvidenceRetriever:
    source = InMemoryKnowledgeSource(
        source_id="textbook",
        documents=(
            KnowledgeDocument(
                document_id="doc_equations",
                content=(
                    "To solve 2x + 3 = 11, subtract 3 from both sides "
                    "then divide by 2."
                ),
                source_id="textbook",
                metadata={"title": "Linear equations", "topic": "algebra"},
            ),
        ),
    )
    return EvidenceRetriever(sources=(source,))


class _FailingRetriever(Retriever):
    version = "1.0.0"

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        raise RuntimeError("knowledge index unavailable")


class _SlowRetriever(Retriever):
    version = "1.0.0"

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        await asyncio.sleep(1.0)
        raise AssertionError("timeout should cancel retrieval")


@pytest.mark.asyncio
async def test_retrieval_populates_evidence_and_tutor_grounds_response() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment(recommended="rar.evidence_request")],
        tutor_script=[
            {
                "response_text": (
                    "How do you know? Cite [textbook:doc_equations]."
                )
            }
        ],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry, retriever=_retriever())
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="How do I solve 2x + 3 = 11?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.intervention_id == "rar.evidence_request"
    assert result.response_text is not None
    assert result.failure is None
    assert result.auxiliary_outputs["retrieval"]["evidence_ids"] == [
        "textbook:doc_equations"
    ]
    assert result.auxiliary_outputs["retrieval"]["strategy_name"] == "token_overlap"

    moderator_context = moderator.calls[0][1]
    assert [item.evidence_id for item in moderator_context.evidence] == [
        "textbook:doc_equations"
    ]
    assert moderator_context.metadata["retrieval"]["returned_count"] == 1
    tutor_context = tutor.calls[0][1]
    assert [item.evidence_id for item in tutor_context.evidence] == [
        "textbook:doc_equations"
    ]
    assert tutor.calls[0][0].payload["constraints"] == {
        "require_evidence_grounding": True,
        "max_response_chars": 1200,
    }

    assert EventType.EVIDENCE_RETRIEVED in events
    assert events.index(EventType.EVIDENCE_RETRIEVED) < events.index(
        EventType.POLICY_EVALUATED
    )
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    trace = sink.traces[0]
    assert trace.outcome_status == "completed"
    assert any(
        step.name == "evidence_retrieval" and step.kind == "retrieval"
        for step in trace.steps
    )
    raw_trace = trace.model_dump_json()
    assert "subtract 3 from both sides" not in raw_trace
    assert "How do I solve" not in raw_trace


@pytest.mark.asyncio
async def test_retrieval_failure_fails_closed_and_is_traced() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[{"response_text": "Should not be called?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry, retriever=_FailingRetriever())
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "retrieval_failed"
    assert "knowledge index unavailable" in result.failure.message
    assert moderator.calls == []
    assert tutor.calls == []
    assert EventType.RETRIEVAL_FAILED in events
    assert EventType.POLICY_EVALUATED not in events
    assert EventType.INTERVENTION_DELIVERED not in events
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    trace = sink.traces[0]
    assert trace.outcome_status == "failed"
    retrieval_steps = [s for s in trace.steps if s.kind == "retrieval"]
    assert len(retrieval_steps) == 1
    assert retrieval_steps[0].status == "failed"
    stored = await framework.store.get_session(session.session_id)
    assert len(stored.interaction_history) == 1


@pytest.mark.asyncio
async def test_retrieval_timeout_fails_closed() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[{"response_text": "Should not be called?"}],
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(
        registry=registry,
        retriever=_SlowRetriever(),
        config=EngineConfig(retrieval_timeout_s=0.01),
    )
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "retrieval_failed"
    assert moderator.calls == []
    assert tutor.calls == []


@pytest.mark.asyncio
async def test_equity_monitor_enriches_context_and_updates_group_state() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[
            {"response_text": "What operation would remove the constant term?"}
        ],
    )
    equity_monitor = EquityMonitor(
        AgentConfig(
            agent_id="equity_monitor",
            version="1.0.0",
            parameters={"threshold": 0.6},
        )
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    registry.register(equity_monitor)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="I don't know how to start.",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.failure is None
    equity = result.auxiliary_outputs["equity_report"]
    assert equity["metric_version"] == "2.0.0"
    assert equity["participant_count"] == 2
    assert equity["silent_participant_ids"] == ["student_02"]
    assert equity["below_threshold"] is True

    moderator_context = moderator.calls[0][1]
    assert moderator_context.metadata["equity_report"] == equity

    stored_group = await framework.store.get_group(session.session_id)
    assert stored_group is not None
    assert len(stored_group.participation_distribution) == 1
    snapshot = stored_group.participation_distribution[0]
    assert snapshot.value == {"student_01": 1.0, "student_02": 0.0}
    assert snapshot.provenance.kind == "observed"
    assert snapshot.provenance.method == "equity_metric:2.0.0"
    assert "equity_monitor" in snapshot.provenance.source

    learner = await framework.store.get_learner(session.session_id, "student_01")
    assert learner is not None
    assert len(learner.observed_uncertainty) == 1
    assert learner.observed_uncertainty[0].value == "i don't know"
    assert learner.observed_uncertainty[0].provenance.kind == "observed"

    assert events.count(EventType.AGENT_INVOKED) == 3
    assert events.count(EventType.STATE_UPDATED) == 3
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    trace = sink.traces[0]
    assert trace.outcome_status == "completed"
    assert any(
        step.name == "equity_monitoring" and step.agent_id == "equity_monitor"
        for step in trace.steps
    )
    assert any(
        step.name == "group_equity_state_update" and step.kind == "state"
        for step in trace.steps
    )


@pytest.mark.asyncio
async def test_equity_monitor_failure_is_explicit_and_blocks_delivery() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[{"response_text": "Should not be called?"}],
    )
    equity_monitor = ScriptedEquityMonitor(
        script=[AgentError(code="agent_timeout", message="equity timeout", retryable=True)]
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    registry.register(equity_monitor)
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
    assert result.failure.code == "agent_timeout"
    assert moderator.calls == []
    assert tutor.calls == []
    assert EventType.AGENT_FAILED in events
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert sink.traces[0].outcome_status == "failed"
    stored = await framework.store.get_session(session.session_id)
    assert len(stored.interaction_history) == 1


@pytest.mark.asyncio
async def test_pedagogical_evaluator_is_advisory_and_recorded() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[
            {"response_text": "What operation would remove the constant term?"}
        ],
    )
    evaluator = ScriptedEvaluator(script=[make_evaluation()])
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    registry.register(evaluator)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.response_text == "What operation would remove the constant term?"
    evaluation = result.auxiliary_outputs["pedagogical_evaluation"]
    assert evaluation["compliant"] is True
    assert evaluation["intervention_id"] == "rar.reflective_questioning"
    assert len(evaluator.calls) == 1
    eval_request, eval_context = evaluator.calls[0]
    assert eval_request.payload["draft_text"] == (
        "What operation would remove the constant term?"
    )
    assert eval_request.payload["validation"]["valid"] is True
    assert eval_context.session.session_id == session.session_id
    assert events.count(EventType.AGENT_INVOKED) == 3
    assert events.index(EventType.RESPONSE_VALIDATED) < events.index(
        EventType.INTERVENTION_DELIVERED
    )
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    trace = sink.traces[0]
    assert trace.outcome_status == "completed"
    assert any(
        step.name == "pedagogical_evaluation_advisory" and step.status == "ok"
        for step in trace.steps
    )


@pytest.mark.asyncio
async def test_noncompliant_evaluator_is_advisory_not_blocking() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[
            {"response_text": "What operation would remove the constant term?"}
        ],
    )
    evaluator = ScriptedEvaluator(
        script=[
            make_evaluation(compliant=False, flags=("tone",))
        ]
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    registry.register(evaluator)
    framework = AMXFL(registry=registry)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.response_text is not None
    assert result.auxiliary_outputs["pedagogical_evaluation"]["compliant"] is False
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    trace = sink.traces[0]
    assert trace.outcome_status == "completed"
    advisory = [
        step
        for step in trace.steps
        if step.name == "pedagogical_evaluation_advisory"
    ]
    assert len(advisory) == 1
    assert advisory[0].status == "failed"
    assert advisory[0].error_code == "evaluation_noncompliant"


@pytest.mark.asyncio
async def test_evaluator_failure_is_explicit_but_deterministic_delivery_continues() -> None:
    moderator, tutor = make_agents(
        moderator_script=[make_assessment()],
        tutor_script=[
            {"response_text": "What operation would remove the constant term?"}
        ],
    )
    evaluator = ScriptedEvaluator(
        script=[
            AgentError(code="agent_timeout", message="evaluator slow", retryable=True)
        ]
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    registry.register(evaluator)
    framework = AMXFL(registry=registry)
    events = await _record_events(framework)
    session = await _session(framework)

    result = await session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )

    assert result.status == "delivered"
    assert result.response_text is not None
    assert result.failure is None
    evaluation = result.auxiliary_outputs["pedagogical_evaluation"]
    assert evaluation["status"] == "failed"
    assert evaluation["error"]["code"] == "agent_timeout"
    assert EventType.AGENT_FAILED in events
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert sink.traces[0].outcome_status == "completed"
    assert any(
        step.name == "pedagogical_evaluation" and step.status == "failed"
        for step in sink.traces[0].steps
    )


@pytest.mark.asyncio
async def test_differentiated_learner_situations_select_different_interventions() -> None:
    moderator = ScriptedModerator(
        script=[
            make_assessment(recommended="rar.reflective_questioning"),
            make_assessment(
                recommended="rar.misconception_correction",
                misconception_target="sign error",
            ),
        ]
    )
    tutor = ScriptedTutor(
        script=[
            {"response_text": "What operation would remove the constant term?"},
            {"response_text": "Let's revisit that sign error step by step."},
        ]
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry)
    first_session = await _session(framework, session_id="sess_request")
    second_session = await _session(framework, session_id="sess_confused")

    direct = await first_session.process(
        learner_id="student_01",
        message="Can you just give me the answer?",
        answer_keys=("4",),
    )
    confused = await second_session.process(
        learner_id="student_01",
        message="I'm confused about the sign error.",
        answer_keys=("4",),
    )

    assert direct.status == "delivered"
    assert confused.status == "delivered"
    assert direct.intervention_id == "rar.reflective_questioning"
    assert confused.intervention_id == "rar.misconception_correction"
    assert direct.intervention_id != confused.intervention_id
    assert len(tutor.calls) == 2

    first_learner = await framework.store.get_learner(
        "sess_request", "student_01"
    )
    second_learner = await framework.store.get_learner(
        "sess_confused", "student_01"
    )
    assert first_learner is not None and first_learner.observed_uncertainty == ()
    assert second_learner is not None
    assert [item.value for item in second_learner.observed_uncertainty] == [
        "i'm confused"
    ]
    sink = framework.engine.trace_sink
    assert isinstance(sink, InMemoryTraceSink)
    assert {trace.selected_intervention_id for trace in sink.traces} == {
        "rar.reflective_questioning",
        "rar.misconception_correction",
    }
