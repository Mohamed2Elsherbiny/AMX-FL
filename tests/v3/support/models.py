"""Pydantic contract models used by deterministic v3 mock agents."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import StrictModel


class TextInput(StrictModel):
    text: str


class TextOutput(StrictModel):
    text: str


class StageInput(StrictModel):
    text: str
    previous_text: str | None = None


class AggregateInput(StrictModel):
    text: str = ""
    branches: dict[str, Any] = Field(default_factory=dict)
    selected_step_id: str | None = None


class ReviewProducerInput(StrictModel):
    text: str
    previous_output: dict[str, Any] | None = None
    review_feedback: str | None = None


class ReviewInput(StrictModel):
    producer_output: dict[str, Any]
    cycle: int = 0


class ReviewOutput(StrictModel):
    verdict: Literal["accept", "revise", "reject"]
    feedback: str = ""


class ValidatorInput(StrictModel):
    producer_output: dict[str, Any]
    review_verdict: dict[str, Any]


class EscalationInput(StrictModel):
    question: str
    text: str | None = None


class EscalationOutput(StrictModel):
    text: str
    confidence: float = 1.0
    needs_specialist: bool = False
