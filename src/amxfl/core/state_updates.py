"""Deterministic state update helpers with explicit provenance."""
from __future__ import annotations

from collections.abc import Mapping

from amxfl.core.contracts import InteractionTurn, StateValue, utcnow
from amxfl.core.state import GroupState, LearnerState, Provenance

UNCERTAINTY_CUES: tuple[str, ...] = (
    "i don't know",
    "i do not know",
    "i'm not sure",
    "i am not sure",
    "i'm confused",
    "i am confused",
    "not sure",
)


def detect_explicit_uncertainty(text: str) -> str | None:
    """Return a matched explicit uncertainty cue, if any.

    Only explicit learner statements are detected, so the resulting state is
    recorded as observed rather than inferred.
    """
    lowered = " ".join(text.lower().split())
    for cue in UNCERTAINTY_CUES:
        if cue in lowered:
            return cue
    return None


def apply_learner_turn_update(
    learner: LearnerState, turn: InteractionTurn, *, learner_id: str
) -> LearnerState:
    """Record an observed learner turn without inferring understanding."""
    if turn.role != "learner" or turn.speaker_id != learner_id:
        raise ValueError("apply_learner_turn_update requires the learner's own turn")
    observed_uncertainty = learner.observed_uncertainty
    cue = detect_explicit_uncertainty(turn.text)
    if cue is not None:
        observed_uncertainty = (
            *observed_uncertainty,
            StateValue[str](
                value=cue,
                provenance=Provenance(
                    kind="observed",
                    source=f"turn:{turn.turn_id}",
                    method="explicit_uncertainty_cue",
                ),
            ),
        )
    return learner.model_copy(
        update={
            "observed_uncertainty": observed_uncertainty,
            "observed_response_count": learner.observed_response_count + 1,
            "updated_at": utcnow(),
        }
    )


def apply_group_participation_update(
    group: GroupState,
    distribution: Mapping[str, float],
    *,
    source: str,
    method: str,
) -> GroupState:
    """Append an observed participation distribution snapshot to group state."""
    normalized = {str(key): float(value) for key, value in sorted(distribution.items())}
    snapshot = StateValue[dict[str, float]](
        value=normalized,
        provenance=Provenance(
            kind="observed",
            source=source,
            method=method,
        ),
    )
    return group.model_copy(
        update={
            "participation_distribution": (
                *group.participation_distribution,
                snapshot,
            ),
            "updated_at": utcnow(),
        }
    )
