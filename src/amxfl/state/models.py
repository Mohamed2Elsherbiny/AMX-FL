"""Versioned typed/scoped state envelopes and commit contracts for v3."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from amxfl.core.contracts import Provenance, StrictModel, new_id, utcnow
from amxfl.observability.tracing import canonical_hash

StateScope = Literal[
    "framework_run",
    "session",
    "environment",
    "learner",
    "group",
    "task",
    "agent_run",
    "knowledge",
    "policy_audit",
]

STATE_SCOPES: tuple[str, ...] = (
    "framework_run",
    "session",
    "environment",
    "learner",
    "group",
    "task",
    "agent_run",
    "knowledge",
    "policy_audit",
)


class StateEnvelope(StrictModel):
    """Immutable authoritative snapshot for one scoped state object."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    scope: StateScope
    scope_id: str = Field(min_length=1)
    revision: int = Field(ge=0)
    value: dict[str, Any] = Field(default_factory=dict)
    last_event_seq: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utcnow)
    provenance: Provenance | None = None
    tombstone: bool = False
    content_id: str | None = None

    @property
    def key(self) -> str:
        return f"{self.scope}:{self.scope_id}"

    def digest(self) -> str:
        """SHA-256 digest of the authoritative snapshot representation."""
        return canonical_hash(self.model_dump(mode="json"))


class StateProposal(StrictModel):
    """Typed state-change proposal accepted only by the State Manager."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    proposal_id: str = Field(default_factory=lambda: new_id("proposal"))
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    scope: StateScope
    scope_id: str = Field(min_length=1)
    expected_revision: int = Field(ge=0)
    changes: dict[str, Any]
    provenance: Provenance
    actor: str = Field(default="coordinator", min_length=1)
    causation_id: str | None = None
    policy_decision_id: str | None = None

    @model_validator(mode="after")
    def _validate_changes_nonempty(self) -> StateProposal:
        if not self.changes:
            raise ValueError("StateProposal.changes must not be empty")
        return self


class CommitResult(StrictModel):
    """Result of one atomic snapshot+journal state commit."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    snapshot: StateEnvelope
    journal_event_id: str = Field(min_length=1)
    journal_seq: int = Field(ge=1)
    content_id: str | None = None


__all__ = [
    "STATE_SCOPES",
    "CommitResult",
    "StateEnvelope",
    "StateProposal",
    "StateScope",
]
