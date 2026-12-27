"""Typed cross-boundary contracts shared by agents, providers, and orchestration."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utcnow() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Return a prefixed opaque identifier."""
    return f"{prefix}_{uuid4().hex}"


class StrictModel(BaseModel):
    """Base model: reject unknown fields and make instances immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)


T = TypeVar("T")


class Provenance(StrictModel):
    """Explicit distinction between observed and inferred state."""

    kind: Literal["observed", "inferred", "system"]
    source: str
    method: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    at: datetime = Field(default_factory=utcnow)


class StateValue(StrictModel, Generic[T]):
    """A typed value carrying provenance."""

    value: T
    provenance: Provenance


class EvidenceItem(StrictModel):
    """Retrieval/evidence record used for grounding validation (M2/M3)."""

    evidence_id: str
    content: str
    source_id: str
    source_type: str
    relevance_score: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    retrieved_at: datetime = Field(default_factory=utcnow)


class InteractionTurn(StrictModel):
    """One immutable turn in session history."""

    turn_id: str = Field(default_factory=lambda: new_id("turn"))
    speaker_id: str
    role: Literal["learner", "tutor", "moderator", "system"]
    text: str
    at: datetime = Field(default_factory=utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentCapabilities(StrictModel):
    """What an agent declares it can handle."""

    roles: tuple[str, ...]
    input_models: tuple[str, ...]
    output_models: tuple[str, ...]
    requires_provider: bool = False


class AgentConfig(StrictModel):
    """Validated per-agent execution configuration."""

    agent_id: str
    version: str
    timeout_s: float = Field(default=30.0, gt=0.0, le=600.0)
    max_retries: int = Field(default=0, ge=0, le=5)
    enabled: bool = True
    parameters: dict[str, Any] = Field(default_factory=dict)


class AgentRequest(StrictModel):
    """Task envelope passed from deterministic orchestration to an agent."""

    request_id: str = Field(default_factory=lambda: new_id("req"))
    session_id: str
    turn_id: str
    task: str
    payload: dict[str, Any] = Field(default_factory=dict)
    trace_id: str
    created_at: datetime = Field(default_factory=utcnow)


class GeneratedResponse(StrictModel):
    """Structured candidate response returned by a response-generating agent."""

    response_text: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TokenUsage(StrictModel):
    """Provider token accounting."""

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class AgentError(StrictModel):
    """Explicit error returned in an AgentResponse envelope."""

    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class AgentResponse(StrictModel):
    """Structured envelope returned by every agent."""

    request_id: str
    agent_id: str
    agent_version: str
    status: Literal["ok", "error"]
    output: dict[str, Any] = Field(default_factory=dict)
    error: AgentError | None = None
    latency_ms: float = Field(ge=0.0)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    provider: str | None = None
    model: str | None = None
    trace_id: str

    @model_validator(mode="after")
    def _validate_status_error_consistency(self) -> "AgentResponse":
        if self.status == "error" and self.error is None:
            raise ValueError("status='error' requires an AgentError")
        if self.status == "ok" and self.error is not None:
            raise ValueError("status='ok' must not include an AgentError")
        return self
