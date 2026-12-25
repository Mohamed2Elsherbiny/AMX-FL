"""Execution context and turn-level request/result envelopes."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import (
    AgentError,
    EvidenceItem,
    StrictModel,
    new_id,
)
from amxfl.core.state import GroupState, LearnerState, SessionState


class AgentContext(StrictModel):
    """Read-only snapshot passed to an agent for a single execution."""

    trace_id: str
    session: SessionState
    learners: dict[str, LearnerState] = Field(default_factory=dict)
    group: GroupState | None = None
    evidence: tuple[EvidenceItem, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)


class TurnRequest(StrictModel):
    """External learning-environment input for one learner turn."""

    session_id: str
    learner_id: str
    message: str = Field(min_length=1, max_length=4000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    evidence: tuple[EvidenceItem, ...] = ()
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)


class TurnResult(StrictModel):
    """Result returned by orchestration for one turn."""

    turn_id: str = Field(default_factory=lambda: new_id("turn"))
    trace_id: str
    status: Literal["delivered", "no_intervention", "held", "failed"]
    intervention_id: str | None = None
    response_text: str | None = None
    validation_report_id: str | None = None
    failure: AgentError | None = None
    auxiliary_outputs: dict[str, Any] = Field(default_factory=dict)
