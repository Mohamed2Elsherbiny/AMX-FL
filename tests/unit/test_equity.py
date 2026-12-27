from __future__ import annotations

import math

import pytest

from amxfl.agents import EquityMonitor, compute_equity_report
from amxfl.core.context import AgentContext
from amxfl.core.contracts import AgentConfig, AgentRequest, InteractionTurn
from amxfl.core.errors import ConfigurationError
from amxfl.core.state import GroupState, SessionState


def _turn(speaker: str, role: str = "learner", text: str = "hello") -> InteractionTurn:
    return InteractionTurn(speaker_id=speaker, role=role, text=text)


def test_equity_metric_v2_includes_silent_roster_and_excludes_tutor_turns() -> None:
    report = compute_equity_report(
        session_id="s1",
        participant_ids=("a", "b", "c"),
        turns=(
            _turn("a"),
            _turn("a"),
            _turn("b"),
            _turn("c", role="tutor"),
        ),
        threshold=0.85,
    )
    assert report.metric_version == "2.0.0"
    assert report.participant_count == 3
    assert report.active_participant_count == 2
    assert report.utterance_counts == {"a": 2, "b": 1, "c": 0}
    assert report.participation_distribution == {
        "a": 2 / 3,
        "b": 1 / 3,
        "c": 0.0,
    }
    assert report.silent_participant_ids == ("c",)
    expected_entropy = (
        -(2 / 3) * math.log2(2 / 3) - (1 / 3) * math.log2(1 / 3)
    ) / math.log2(3)
    assert report.entropy_norm is not None
    assert abs(report.entropy_norm - expected_entropy) < 1e-12
    assert report.below_threshold is True


def test_equity_metric_balanced_participation_not_below_threshold() -> None:
    report = compute_equity_report(
        session_id="s1",
        participant_ids=("a", "b"),
        turns=(_turn("a"), _turn("b")),
        threshold=0.85,
    )
    assert report.entropy_norm == 1.0
    assert report.below_threshold is False
    assert report.silent_participant_ids == ()


def test_equity_metric_single_participant_and_empty_edges() -> None:
    single = compute_equity_report(
        session_id="s1",
        participant_ids=("a",),
        turns=(_turn("a"),),
        threshold=0.85,
    )
    assert single.entropy_norm is None
    assert single.below_threshold is False
    assert single.active_participant_count == 1

    empty = compute_equity_report(
        session_id="s1",
        participant_ids=(),
        turns=(),
    )
    assert empty.participant_count == 0
    assert empty.active_participant_count == 0
    assert empty.entropy_norm is None
    assert empty.below_threshold is False
    assert empty.participation_distribution == {}
    assert empty.silent_participant_ids == ()


def test_equity_metric_adds_unlisted_speakers_and_validates_threshold() -> None:
    report = compute_equity_report(
        session_id="s1",
        participant_ids=("a",),
        turns=(_turn("a"), _turn("unlisted")),
    )
    assert report.participant_count == 2
    assert report.utterance_counts == {"a": 1, "unlisted": 1}
    assert report.active_participant_count == 2

    with pytest.raises(ValueError):
        compute_equity_report(
            session_id="s1", participant_ids=("a",), turns=(), threshold=1.5
        )


@pytest.mark.asyncio
async def test_equity_monitor_agent_executes_deterministically() -> None:
    monitor = EquityMonitor(
        AgentConfig(
            agent_id="equity_monitor",
            version="1.0.0",
            parameters={"threshold": 0.6},
        )
    )
    session = SessionState(
        session_id="s1",
        environment="collaborative",
        learning_objective="Solve equations",
        activity="discussion",
        participant_ids=("a", "b", "c"),
        interaction_history=(_turn("a"), _turn("a")),
    )
    request = AgentRequest(
        session_id="s1", turn_id="t1", task="equity_monitoring", trace_id="tr1"
    )
    context = AgentContext(trace_id="tr1", session=session)
    response = await monitor.execute(request, context)
    assert response.status == "ok"
    assert response.agent_id == "equity_monitor"
    assert response.output["metric_version"] == "2.0.0"
    assert response.output["participant_count"] == 3
    assert response.output["silent_participant_ids"] == ["b", "c"]
    assert response.output["below_threshold"] is True

    context_with_group = context.model_copy(
        update={
            "group": GroupState(
                group_id="g1",
                session_id="s1",
                participant_ids=("a", "b", "c"),
            )
        }
    )
    response_with_group = await monitor.execute(request, context_with_group)
    assert response_with_group.output["participant_count"] == 3


def test_equity_monitor_rejects_invalid_threshold_configuration() -> None:
    with pytest.raises(ConfigurationError):
        EquityMonitor(
            AgentConfig(
                agent_id="equity_monitor",
                version="1.0.0",
                parameters={"threshold": 2.0},
            )
        )
    with pytest.raises(ConfigurationError):
        EquityMonitor(
            AgentConfig(
                agent_id="equity_monitor",
                version="1.0.0",
                parameters={"threshold": True},
            )
        )
