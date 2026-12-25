from __future__ import annotations

import json

import pytest

from amxfl.agents import (
    LearningTutor,
    PedagogicalEvaluation,
    PedagogicalEvaluator,
    RARModerator,
)
from amxfl.core.context import AgentContext
from amxfl.core.contracts import AgentConfig, AgentRequest
from amxfl.core.errors import ConfigurationError
from amxfl.core.state import SessionState
from amxfl.policies.interventions import load_default_catalog
from amxfl.policies.models import SituationAssessment
from amxfl.providers.base import ProviderAuthError, ProviderTimeoutError
from amxfl.providers.fake import FakeProvider
from tests.helpers import make_assessment, make_evaluation


def _config(agent_id: str, **overrides) -> AgentConfig:
    parameters = {
        "model": "test-model",
        "temperature": 0.1,
        "max_tokens": 256,
    }
    parameters.update(overrides)
    return AgentConfig(
        agent_id=agent_id,
        version="1.0.0",
        parameters=parameters,
    )


def _session() -> SessionState:
    return SessionState(
        session_id="s1",
        environment="collaborative",
        learning_objective="Solve 2x + 3 = 11",
        activity="discussion",
        current_question="What is x?",
        participant_ids=("student_01", "student_02"),
    )


def _context() -> AgentContext:
    return AgentContext(trace_id="tr1", session=_session())


def _request(task: str, payload: dict | None = None) -> AgentRequest:
    return AgentRequest(
        session_id="s1",
        turn_id="t1",
        task=task,
        payload=payload or {"learner_id": "student_01", "message": "Please help"},
        trace_id="tr1",
    )


@pytest.mark.asyncio
async def test_rar_moderator_returns_schema_valid_assessment() -> None:
    assessment = make_assessment()
    provider = FakeProvider([assessment.model_dump_json()])
    moderator = RARModerator(_config("rar_moderator"), provider)
    response = await moderator.execute(_request("situation_assessment"), _context())

    assert response.status == "ok"
    assert response.output == assessment.model_dump(mode="json")
    assert response.provider == "fake"
    assert response.model == "test-model"
    assert moderator.validate_output(response.output).valid
    assert provider.call_count == 1
    completion_request = provider.requests[0]
    assert completion_request.model == "test-model"
    assert completion_request.temperature == 0.1
    assert completion_request.max_tokens == 256
    assert "RAR moderator" in completion_request.messages[0].content
    assert "rar.reflective_questioning" in completion_request.messages[0].content
    assert "SituationAssessment" in completion_request.messages[1].content


@pytest.mark.asyncio
async def test_rar_moderator_malformed_and_invalid_outputs_are_typed_errors() -> None:
    provider = FakeProvider(["not json", json.dumps({"wrong": "fields"}), "[]"])
    moderator = RARModerator(_config("rar_moderator"), provider)
    for expected_retryable in (True, True, True):
        response = await moderator.execute(
            _request("situation_assessment"), _context()
        )
        assert response.status == "error"
        assert response.error is not None
        assert response.error.code == "agent_schema_invalid"
        assert response.error.retryable is expected_retryable


@pytest.mark.asyncio
async def test_agents_map_provider_errors_to_typed_error_envelopes() -> None:
    moderator = RARModerator(
        _config("rar_moderator"),
        FakeProvider([ProviderAuthError("bad key")]),
    )
    response = await moderator.execute(_request("situation_assessment"), _context())
    assert response.status == "error"
    assert response.error is not None
    assert response.error.code == "provider_auth_failed"
    assert response.error.retryable is False

    tutor = LearningTutor(
        _config("learning_tutor"),
        FakeProvider([ProviderTimeoutError("slow")]),
    )
    timed_out = await tutor.execute(_request("intervention_response"), _context())
    assert timed_out.status == "error"
    assert timed_out.error is not None
    assert timed_out.error.code == "provider_timeout"
    assert timed_out.error.retryable is True


@pytest.mark.asyncio
async def test_learning_tutor_prompt_contains_selected_intervention_and_evidence() -> None:
    intervention = load_default_catalog().get("rar.reflective_questioning")
    provider = FakeProvider(
        [json.dumps({"response_text": "What operation removes 3?"})]
    )
    tutor = LearningTutor(_config("learning_tutor"), provider)
    request = _request(
        "intervention_response",
        {
            "learner_id": "student_01",
            "message": "Give me the answer",
            "intervention": intervention.model_dump(mode="json"),
            "assessment": make_assessment().model_dump(mode="json"),
            "constraints": {"max_response_chars": 500},
        },
    )
    response = await tutor.execute(request, _context())
    assert response.status == "ok"
    assert response.output["response_text"] == "What operation removes 3?"
    user_prompt = provider.requests[0].messages[1].content
    assert "rar.reflective_questioning" in user_prompt
    assert "Never reveal" in provider.requests[0].messages[0].content
    assert "GeneratedResponse" in user_prompt


@pytest.mark.asyncio
async def test_pedagogical_evaluator_returns_strict_advisory_evaluation() -> None:
    provider = FakeProvider([json.dumps(make_evaluation())])
    evaluator = PedagogicalEvaluator(_config("pedagogical_evaluator"), provider)
    request = _request(
        "pedagogical_evaluation",
        {
            "intervention": {"intervention_id": "rar.reflective_questioning"},
            "assessment": make_assessment().model_dump(mode="json"),
            "draft_text": "What operation removes 3?",
            "validation": {"valid": True},
        },
    )
    response = await evaluator.execute(request, _context())
    assert response.status == "ok"
    evaluation = PedagogicalEvaluation.model_validate(response.output)
    assert evaluation.compliant is True
    assert evaluation.intervention_id == "rar.reflective_questioning"
    assert "PedagogicalEvaluation" in provider.requests[0].messages[1].content

    invalid_provider = FakeProvider([json.dumps({"compliant": True})])
    invalid = await PedagogicalEvaluator(
        _config("pedagogical_evaluator"), invalid_provider
    ).execute(request, _context())
    assert invalid.status == "error"
    assert invalid.error is not None
    assert invalid.error.code == "agent_schema_invalid"
    assert invalid.error.retryable is True


def test_agent_model_config_validation_fails_fast() -> None:
    with pytest.raises(ConfigurationError):
        RARModerator(
            AgentConfig(
                agent_id="rar_moderator",
                version="1.0.0",
                parameters={"temperature": 0.0},
            ),
            FakeProvider(),
        )
    with pytest.raises(ConfigurationError):
        LearningTutor(
            _config("learning_tutor", temperature=3.0),
            FakeProvider(),
        )
    with pytest.raises(ConfigurationError):
        RARModerator(
            _config("rar_moderator", max_tokens=0),
            FakeProvider(),
        )
    with pytest.raises(ConfigurationError):
        RARModerator(
            _config("rar_moderator"),
            None,
        )


def test_situation_assessment_contract_is_strict() -> None:
    assessment = SituationAssessment.model_validate(make_assessment().model_dump())
    assert assessment.recommended_intervention_id == "rar.reflective_questioning"
    with pytest.raises(Exception):
        SituationAssessment.model_validate({"unexpected": "field"})
