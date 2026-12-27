"""Typed session, learner, and group state models with provenance."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from amxfl.core.contracts import (
    InteractionTurn,
    Provenance,
    StateValue,
    StrictModel,
    utcnow,
)


class SessionState(StrictModel):
    """Current activity/session context."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    session_id: str
    environment: str
    learning_objective: str
    activity: str
    current_question: str | None = None
    participant_ids: tuple[str, ...] = ()
    interaction_history: tuple[InteractionTurn, ...] = ()
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class LearnerState(StrictModel):
    """Per-learner observed and inferred state, explicitly separated."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    learner_id: str
    session_id: str
    observed_uncertainty: tuple[StateValue[str], ...] = ()
    observed_misconceptions: tuple[StateValue[str], ...] = ()
    inferred_understanding: tuple[StateValue[float], ...] = ()
    assistance_history: tuple[InteractionTurn, ...] = ()
    observed_response_count: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utcnow)


class GroupState(StrictModel):
    """Collaborative group context and participation information."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    group_id: str
    session_id: str
    participant_ids: tuple[str, ...] = ()
    participation_distribution: tuple[StateValue[dict[str, float]], ...] = ()
    unresolved_disagreements: tuple[StateValue[str], ...] = ()
    shared_conclusions: tuple[StateValue[str], ...] = ()
    collaborative_progress: tuple[StateValue[float], ...] = ()
    updated_at: datetime = Field(default_factory=utcnow)


__all__ = [
    "GroupState",
    "InteractionTurn",
    "LearnerState",
    "Provenance",
    "SessionState",
    "StateValue",
]
