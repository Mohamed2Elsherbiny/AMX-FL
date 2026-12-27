"""Versioned input/output contracts for the P5 experiment harness.

Contracts live only in this experimental package; they are registered into a
``ContractCatalog`` from ``amxfl.coordination.validation`` at harness construction time.
No core v3 module imports this package.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from amxfl.coordination.validation import ContractCatalog
from amxfl.core.contracts import StrictModel

# Contract identifiers (input, output) per S1 experiment capability.
PIPELINE_INPUT = "s1.pipeline.in.v1"
PIPELINE_OUTPUT = "s1.pipeline.out.v1"
REVIEW_INPUT = "s1.review.in.v1"
REVIEW_OUTPUT = "s1.review.out.v1"
ESCALATION_INPUT = "s1.escalation.in.v1"
ESCALATION_OUTPUT = "s1.escalation.out.v1"
FIXTURE_INPUT = "s2.fixture.in.v1"
FIXTURE_OUTPUT = "s2.fixture.out.v1"

EXPERIMENT_CAPABILITY_VERSION = "1.0.0"

CONTRACTS: dict[str, tuple[str, str]] = {
    "s1.pipeline": (PIPELINE_INPUT, PIPELINE_OUTPUT),
    "s1.review": (REVIEW_INPUT, REVIEW_OUTPUT),
    "s1.escalation": (ESCALATION_INPUT, ESCALATION_OUTPUT),
    "s2.fixture": (FIXTURE_INPUT, FIXTURE_OUTPUT),
}


class PipelineInput(StrictModel):
    task_kind: str = Field(min_length=1)
    text: str
    risk_level: int = Field(default=1, ge=0, le=10)
    misconception_count: int = Field(default=0, ge=0)
    requested_actions: tuple[str, ...] = ()
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class PipelineOutput(StrictModel):
    summary: str = ""
    text: str | None = None
    confidence: float | None = None
    misconception_count: int | None = None
    selected_action: str | None = None
    risk_level: int | None = None
    decision_id: str | None = None


class ReviewInput(StrictModel):
    producer_output: dict[str, Any]
    previous_output: dict[str, Any] | None = None
    review_feedback: str | None = None
    cycle: int = 0


class ReviewOutput(StrictModel):
    verdict: Literal["accept", "revise", "reject"]
    feedback: str = ""


class EscalationInput(StrictModel):
    question: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    risk_level: int = Field(default=1, ge=0, le=10)
    needs_specialist: bool = False


class EscalationOutput(StrictModel):
    text: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    needs_specialist: bool = Field(default=False)


class FixtureInput(StrictModel):
    prompt: str
    response_version: str


class FixtureOutput(StrictModel):
    recorded_response: str
    model: str
    provider: str


# NOTE: catalog registration happens in the harness; this file only declares models.


def register_experiment_contracts(catalog: ContractCatalog) -> ContractCatalog:
    """Register every S1/S2 experiment contract in the catalog."""
    catalog.register_input(PIPELINE_INPUT, PipelineInput)
    catalog.register_output(PIPELINE_OUTPUT, PipelineOutput)
    catalog.register_input(REVIEW_INPUT, ReviewInput)
    catalog.register_output(REVIEW_OUTPUT, ReviewOutput)
    catalog.register_input(ESCALATION_INPUT, EscalationInput)
    catalog.register_output(ESCALATION_OUTPUT, EscalationOutput)
    catalog.register_input(FIXTURE_INPUT, FixtureInput)
    catalog.register_output(FIXTURE_OUTPUT, FixtureOutput)
    return catalog


__all__ = [
    "CONTRACTS",
    "ESCALATION_INPUT",
    "ESCALATION_OUTPUT",
    "EXPERIMENT_CAPABILITY_VERSION",
    "FIXTURE_INPUT",
    "FIXTURE_OUTPUT",
    "PIPELINE_INPUT",
    "PIPELINE_OUTPUT",
    "REVIEW_INPUT",
    "REVIEW_OUTPUT",
    "EscalationInput",
    "EscalationOutput",
    "FixtureInput",
    "FixtureOutput",
    "PipelineInput",
    "PipelineOutput",
    "ReviewInput",
    "ReviewOutput",
    "register_experiment_contracts",
]
