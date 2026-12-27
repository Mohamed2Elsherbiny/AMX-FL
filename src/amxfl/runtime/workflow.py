"""Versioned workflow and recovery declarations for the P2 supervised runtime."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from amxfl.coordination.contracts import Budget
from amxfl.coordination.descriptors import PermittedScope
from amxfl.coordination.protocols import StepSpec
from amxfl.core.contracts import StrictModel


class RecoveryPolicy(StrictModel):
    """Bounded, declarative failure recovery for supervised task attempts."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    retry_on_timeout: bool = True
    retry_on_retryable_failure: bool = True
    retry_on_agent_exception: bool = True
    retry_on_malformed: bool = False
    exhausted_status: Literal["failed", "held"] = "failed"
    malformed_status: Literal["failed", "held"] = "failed"


class WorkflowSpec(StrictModel):
    """Declarative ordered workflow executed by the P2 Runtime Supervisor."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    workflow_id: str = Field(min_length=1)
    workflow_version: str = Field(min_length=1)
    steps: tuple[StepSpec, ...] = Field(min_length=1)
    budget: Budget
    permitted_scope: PermittedScope = Field(default_factory=PermittedScope)
    policy_versions: dict[str, str] = Field(
        default_factory=lambda: {"structural": "1.0.0"}
    )
    config: dict[str, Any] = Field(default_factory=dict)
    seed: int = 0
    state_scope_ids: dict[str, str] = Field(default_factory=dict)
    required_state_scopes: tuple[str, ...] = ()
    redact_fields: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    recovery: RecoveryPolicy = Field(default_factory=RecoveryPolicy)

    @model_validator(mode="after")
    def _validate_steps(self) -> WorkflowSpec:
        ids = [step.step_id for step in self.steps]
        if len(ids) != len(set(ids)):
            duplicates = sorted({item for item in ids if ids.count(item) > 1})
            raise ValueError(
                "Workflow steps must have unique step_id values: "
                + ", ".join(duplicates)
            )
        if any(not scope.strip() for scope in self.required_state_scopes):
            raise ValueError("required_state_scopes entries must be non-empty")
        if len(self.required_state_scopes) != len(set(self.required_state_scopes)):
            raise ValueError("required_state_scopes must not contain duplicates")
        return self


__all__ = ["RecoveryPolicy", "WorkflowSpec"]
