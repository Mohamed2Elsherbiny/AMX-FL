"""Deterministic, versioned participation-equity monitoring (metric v2)."""
from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from pydantic import Field

from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentRequest,
    AgentResponse,
    InteractionTurn,
    StrictModel,
    new_id,
    utcnow,
)
from amxfl.core.errors import ConfigurationError

EQUITY_METRIC_VERSION = "2.0.0"


class EquityReport(StrictModel):
    """Versioned participation report; all participants stay in the denominator."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    report_id: str = Field(default_factory=lambda: new_id("eq"))
    session_id: str
    metric_version: str = EQUITY_METRIC_VERSION
    threshold: float = Field(ge=0.0, le=1.0)
    participant_count: int = Field(ge=0)
    active_participant_count: int = Field(ge=0)
    silent_participant_ids: tuple[str, ...] = ()
    utterance_counts: dict[str, int] = Field(default_factory=dict)
    participation_distribution: dict[str, float] = Field(default_factory=dict)
    entropy_norm: float | None = Field(default=None, ge=0.0, le=1.0)
    below_threshold: bool
    computed_at: datetime = Field(default_factory=utcnow)


def _normalized_entropy(counts: list[int]) -> float | None:
    """Shannon entropy normalized by log2(n); None when fewer than 2 participants."""
    if len(counts) < 2:
        return None
    total = sum(counts)
    if total <= 0:
        return 0.0
    entropy = 0.0
    for count in counts:
        if count == 0:
            continue
        probability = count / total
        entropy -= probability * math.log2(probability)
    return entropy / math.log2(len(counts))


def compute_equity_report(
    *,
    session_id: str,
    participant_ids: Iterable[str],
    turns: Iterable[InteractionTurn],
    threshold: float = 0.85,
) -> EquityReport:
    """Compute observed learner participation with zero-count participants included."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be in [0, 1]")
    participants = set(participant_ids)
    learner_turns = [
        turn for turn in turns if turn.role == "learner"
    ]
    # Include learner speakers not in an explicit roster so active voices are
    # never silently dropped; roster members with zero turns remain at zero.
    participants.update(turn.speaker_id for turn in learner_turns)
    ordered = sorted(participants)
    counts = {participant: 0 for participant in ordered}
    for turn in learner_turns:
        counts[turn.speaker_id] += 1
    total = sum(counts.values())
    distribution = {
        participant: (count / total if total > 0 else 0.0)
        for participant, count in counts.items()
    }
    entropy_norm = _normalized_entropy([counts[p] for p in ordered])
    silent = tuple(participant for participant in ordered if counts[participant] == 0)
    active = sum(1 for count in counts.values() if count > 0)
    below_threshold = entropy_norm is not None and entropy_norm < threshold
    return EquityReport(
        session_id=session_id,
        threshold=threshold,
        participant_count=len(ordered),
        active_participant_count=active,
        silent_participant_ids=silent,
        utterance_counts=counts,
        participation_distribution=distribution,
        entropy_norm=entropy_norm,
        below_threshold=below_threshold,
    )


class EquityMonitor(BaseAgent):
    """Compute a versioned equity report from observed learner interaction turns."""

    agent_id = "equity_monitor"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("equity_monitor",),
        input_models=("AgentRequest",),
        output_models=("EquityReport",),
        requires_provider=False,
    )
    output_model = EquityReport

    def __init__(self, config, provider=None) -> None:
        super().__init__(config, provider)
        raw_threshold = config.parameters.get("threshold", 0.85)
        if (
            isinstance(raw_threshold, bool)
            or not isinstance(raw_threshold, (int, float))
            or not 0.0 <= float(raw_threshold) <= 1.0
        ):
            raise ConfigurationError("'threshold' must be a number in [0, 1]")
        self.threshold = float(raw_threshold)

    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        participant_ids = set(context.session.participant_ids)
        if context.group is not None:
            participant_ids.update(context.group.participant_ids)
        report = compute_equity_report(
            session_id=context.session.session_id,
            participant_ids=participant_ids,
            turns=context.session.interaction_history,
            threshold=self.threshold,
        )
        return AgentResponse(
            request_id=request.request_id,
            agent_id=self.agent_id,
            agent_version=self.version,
            status="ok",
            output=report.model_dump(mode="json"),
            latency_ms=0.0,
            trace_id=request.trace_id,
        )
