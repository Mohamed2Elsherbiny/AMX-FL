"""Versioned task, result, handoff, and proposal contracts for v3 coordination."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from amxfl.coordination.descriptors import PermittedScope
from amxfl.core.contracts import Provenance, StrictModel, TokenUsage, new_id, utcnow

TaskStatus = Literal["ok", "failed", "timeout", "cancelled", "rejected"]
RunStatus = Literal["completed", "failed", "held", "rejected", "cancelled"]
ProtocolName = Literal[
    "sequential",
    "parallel",
    "review_verification",
    "conditional_escalation",
]


class Budget(StrictModel):
    """Execution limits granted to one task or workflow."""

    deadline_ms: int = Field(gt=0)
    max_tokens: int = Field(default=4096, ge=0)
    max_attempts: int = Field(default=1, ge=1, le=5)
    max_tool_calls: int = Field(default=0, ge=0)


class FailureInfo(StrictModel):
    """Typed, content-minimized failure information."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class ActionRequest(StrictModel):
    """An action an agent requests but cannot execute directly."""

    action_id: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None


class StateChangeProposal(StrictModel):
    """A typed proposal for the State Manager; never a direct state write."""

    proposal_id: str = Field(default_factory=lambda: new_id("proposal"))
    task_id: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    expected_revision: int = Field(ge=0)
    changes: dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance


class TaskContract(StrictModel):
    """Complete validated handoff contract for one bounded agent task."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    task_id: str = Field(default_factory=lambda: new_id("task"))
    workflow_run_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    parent_task_id: str | None = None
    capability: str = Field(min_length=1)
    capability_version: str = Field(min_length=1)
    input_contract: str = Field(min_length=1)
    output_contract: str = Field(min_length=1)
    structured_input: dict[str, Any] = Field(default_factory=dict)
    budget: Budget
    permitted_scope: PermittedScope = Field(default_factory=PermittedScope)
    allowed_statuses: tuple[TaskStatus, ...] = (
        "ok",
        "failed",
        "timeout",
        "cancelled",
        "rejected",
    )
    result_contract: Literal["agent_result.v1"] = "agent_result.v1"
    policy_decision_id: str | None = None
    trace_id: str = Field(min_length=1)
    causation_id: str | None = None
    attempt: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _validate_status_contract(self) -> TaskContract:
        if "ok" not in self.allowed_statuses:
            raise ValueError("allowed_statuses must include 'ok'")
        if len(self.allowed_statuses) != len(set(self.allowed_statuses)):
            raise ValueError("allowed_statuses must not contain duplicates")
        return self


class AgentResult(StrictModel):
    """Result envelope returned by a capability agent."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    task_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    agent_id: str = Field(min_length=1)
    status: TaskStatus
    output: dict[str, Any] = Field(default_factory=dict)
    error: FailureInfo | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    actions: tuple[ActionRequest, ...] = ()
    state_proposals: tuple[StateChangeProposal, ...] = ()

    @model_validator(mode="after")
    def _validate_status_error_consistency(self) -> AgentResult:
        if self.status == "ok" and self.error is not None:
            raise ValueError("status='ok' must not include an error")
        if self.status != "ok" and self.error is None:
            raise ValueError("non-ok status requires a FailureInfo error")
        return self


class HandoffRecord(StrictModel):
    """Audit record for one attempted handoff/dispatch."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    handoff_id: str = Field(default_factory=lambda: new_id("handoff"))
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    capability_version: str = Field(min_length=1)
    agent_id: str | None = None
    attempt: int = Field(ge=1)
    contract_validated: bool
    result_validated: bool
    reason: str | None = None
    input_hash: str | None = None
    output_hash: str | None = None
    result_status: TaskStatus | None = None
    occurred_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _validate_validation_flags(self) -> HandoffRecord:
        if self.result_validated and not self.contract_validated:
            raise ValueError("result_validated requires contract_validated")
        if not self.contract_validated and self.result_validated:
            raise ValueError("rejected contract cannot have validated result")
        return self
