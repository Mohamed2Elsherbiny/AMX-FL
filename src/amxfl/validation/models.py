"""Contracts for response validation."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from amxfl.core.context import AgentContext
from amxfl.core.contracts import StrictModel, new_id
from amxfl.policies.interventions import InterventionDefinition
from amxfl.policies.models import SituationAssessment

CheckStatus = Literal["passed", "failed", "not_applicable", "error"]


class CheckResult(StrictModel):
    check_id: str
    check_version: str
    status: CheckStatus
    severity: Literal["info", "warning", "blocking"] = "blocking"
    message: str
    code: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class ResponseValidationRequest(StrictModel):
    trace_id: str
    session_id: str
    intervention: InterventionDefinition
    assessment: SituationAssessment
    draft_text: str
    context: AgentContext
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    attempt: int = Field(default=1, ge=1)


class ResponseValidationReport(StrictModel):
    report_id: str = Field(default_factory=lambda: new_id("val"))
    valid: bool
    verdict: Literal["pass", "retry", "fallback", "block"]
    checks: tuple[CheckResult, ...]
    validator_version: str = "1.0.0"
