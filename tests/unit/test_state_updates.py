from __future__ import annotations

import pytest

from amxfl.core.contracts import InteractionTurn
from amxfl.core.state import GroupState, LearnerState
from amxfl.core.state_updates import (
    apply_group_participation_update,
    apply_learner_turn_update,
    detect_explicit_uncertainty,
)


def _turn(text: str, *, speaker: str = "s1", role: str = "learner") -> InteractionTurn:
    return InteractionTurn(
        turn_id="t1",
        speaker_id=speaker,
        role=role,
        text=text,
    )


def test_explicit_uncertainty_is_observed_with_provenance() -> None:
    learner = LearnerState(learner_id="s1", session_id="sess1")
    updated = apply_learner_turn_update(
        learner, _turn("I don't know where to begin"), learner_id="s1"
    )
    assert updated.observed_response_count == 1
    assert len(updated.observed_uncertainty) == 1
    value = updated.observed_uncertainty[0]
    assert value.value == "i don't know"
    assert value.provenance.kind == "observed"
    assert value.provenance.source == "turn:t1"
    assert value.provenance.method == "explicit_uncertainty_cue"
    assert updated.assistance_history == ()
    assert updated.inferred_understanding == ()


def test_non_cue_turn_increments_count_without_inference() -> None:
    learner = LearnerState(learner_id="s1", session_id="sess1")
    updated = apply_learner_turn_update(
        learner, _turn("The next step is to subtract three."), learner_id="s1"
    )
    assert updated.observed_response_count == 1
    assert updated.observed_uncertainty == ()
    assert updated.inferred_understanding == ()
    assert detect_explicit_uncertainty("I am not sure") == "i am not sure"
    assert detect_explicit_uncertainty("This is clear") is None


def test_learner_turn_update_rejects_other_speaker_or_role() -> None:
    learner = LearnerState(learner_id="s1", session_id="sess1")
    with pytest.raises(ValueError):
        apply_learner_turn_update(learner, _turn("hello", speaker="s2"), learner_id="s1")
    with pytest.raises(ValueError):
        apply_learner_turn_update(
            learner, _turn("hello", role="tutor"), learner_id="s1"
        )


def test_group_participation_snapshot_is_sorted_and_provenanced() -> None:
    group = GroupState(
        group_id="g1", session_id="sess1", participant_ids=("a", "b")
    )
    updated = apply_group_participation_update(
        group,
        {"b": 0.25, "a": 0.75},
        source="equity_monitor:eq1",
        method="equity_metric:2.0.0",
    )
    assert len(updated.participation_distribution) == 1
    snapshot = updated.participation_distribution[0]
    assert snapshot.value == {"a": 0.75, "b": 0.25}
    assert list(snapshot.value) == ["a", "b"]
    assert snapshot.provenance.kind == "observed"
    assert snapshot.provenance.source == "equity_monitor:eq1"
    assert snapshot.provenance.method == "equity_metric:2.0.0"

    updated_again = apply_group_participation_update(
        updated,
        {"a": 0.5, "b": 0.5},
        source="equity_monitor:eq2",
        method="equity_metric:2.0.0",
    )
    assert len(updated_again.participation_distribution) == 2
    assert updated_again.participation_distribution[1].value == {"a": 0.5, "b": 0.5}
    # Original immutable state is untouched.
    assert len(group.participation_distribution) == 0
