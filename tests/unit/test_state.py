from __future__ import annotations

import pytest

from amxfl.core.contracts import InteractionTurn, StateValue
from amxfl.core.errors import StateNotFoundError
from amxfl.core.state import GroupState, LearnerState, Provenance, SessionState
from amxfl.core.store import InMemorySessionStore


def _session(session_id: str = "s1") -> SessionState:
    return SessionState(
        session_id=session_id,
        environment="collaborative",
        learning_objective="Understand quadratic equations",
        activity="discussion",
        participant_ids=("student_01", "student_02"),
    )


def test_state_models_round_trip_and_separate_types() -> None:
    learner = LearnerState(
        learner_id="student_01",
        session_id="s1",
        observed_uncertainty=(
            StateValue[str](
                value="I don't know where to start",
                provenance=Provenance(kind="observed", source="turn:1"),
            ),
        ),
        inferred_understanding=(
            StateValue[float](
                value=0.35,
                provenance=Provenance(
                    kind="inferred",
                    source="agent:evaluator",
                    method="heuristic",
                    confidence=0.5,
                ),
            ),
        ),
        observed_response_count=1,
    )
    group = GroupState(group_id="g1", session_id="s1", participant_ids=("student_01", "student_02"))
    dumped = learner.model_dump(mode="json")
    assert LearnerState.model_validate(dumped) == learner
    assert learner.observed_uncertainty[0].provenance.kind == "observed"
    assert learner.inferred_understanding[0].provenance.kind == "inferred"
    assert group.session_id == "s1"


@pytest.mark.asyncio
async def test_store_returns_defensive_copies_and_tracks_turns() -> None:
    store = InMemorySessionStore()
    session = _session()
    created = await store.create_session(session)
    assert created == session

    turn = InteractionTurn(speaker_id="student_01", role="learner", text="Can you give the answer?")
    updated = await store.append_turn("s1", turn)
    assert len(updated.interaction_history) == 1
    assert len((await store.get_session("s1")).interaction_history) == 1

    # Mutating a returned nested value must not mutate stored state.
    fetched = await store.get_session("s1")
    fetched.interaction_history[0].metadata["tampered"] = True  # type: ignore[index]
    fetched_again = await store.get_session("s1")
    assert "tampered" not in fetched_again.interaction_history[0].metadata


@pytest.mark.asyncio
async def test_store_isolates_sessions() -> None:
    store = InMemorySessionStore()
    await store.create_session(_session("s1"))
    await store.create_session(_session("s2"))
    await store.append_turn(
        "s1", InteractionTurn(speaker_id="student_01", role="learner", text="hello")
    )
    assert len((await store.get_session("s1")).interaction_history) == 1
    assert len((await store.get_session("s2")).interaction_history) == 0


@pytest.mark.asyncio
async def test_missing_session_raises_explicit_error() -> None:
    store = InMemorySessionStore()
    with pytest.raises(StateNotFoundError):
        await store.get_session("missing")
    with pytest.raises(StateNotFoundError):
        await store.append_turn(
            "missing", InteractionTurn(speaker_id="u", role="learner", text="x")
        )
