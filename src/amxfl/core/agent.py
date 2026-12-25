"""BaseAgent contract for all AMX-FL agents."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, ClassVar

from pydantic import BaseModel, ValidationError

from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentError,
    AgentRequest,
    AgentResponse,
    StrictModel,
    TokenUsage,
)
from amxfl.core.errors import ConfigurationError
from amxfl.providers.base import ModelProvider


class ValidationResult(StrictModel):
    """Outcome of local agent-side output validation."""

    valid: bool
    errors: tuple[str, ...] = ()


class BaseAgent(ABC):
    """Every agent declares identity/version/capabilities/output schema.

    Agents execute bounded tasks and return structured envelopes; they do not
    own orchestration, call other agents, or mutate shared state directly.
    """

    agent_id: ClassVar[str]
    version: ClassVar[str]
    capabilities: ClassVar[AgentCapabilities]
    output_model: ClassVar[type[BaseModel] | None] = None

    def __init__(self, config: AgentConfig, provider: ModelProvider | None = None) -> None:
        if config.agent_id != self.agent_id:
            raise ConfigurationError(
                f"Agent config id {config.agent_id!r} does not match {self.agent_id!r}"
            )
        if config.version != self.version:
            raise ConfigurationError(
                f"Agent config version {config.version!r} does not match {self.version!r}"
            )
        if self.capabilities.requires_provider and provider is None:
            raise ConfigurationError(f"Agent {self.agent_id!r} requires a model provider")
        self.config = config
        self.provider = provider

    @abstractmethod
    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        """Execute one bounded task and return the structured envelope."""

    def validate_output(self, output: Mapping[str, Any]) -> ValidationResult:
        """Validate output against this agent's declared Pydantic output model."""
        if self.output_model is None:
            return ValidationResult(
                valid=False,
                errors=("agent did not declare an output_model",),
            )
        try:
            self.output_model.model_validate(dict(output))
            return ValidationResult(valid=True)
        except ValidationError as exc:
            return ValidationResult(valid=False, errors=(str(exc),))

    def make_error_response(
        self,
        request: AgentRequest,
        error: AgentError,
        *,
        latency_ms: float = 0.0,
        usage: TokenUsage | None = None,
    ) -> AgentResponse:
        """Build a well-formed error envelope for this agent."""
        return AgentResponse(
            request_id=request.request_id,
            agent_id=self.agent_id,
            agent_version=self.version,
            status="error",
            error=error,
            latency_ms=latency_ms,
            usage=usage or TokenUsage(),
            provider=getattr(self.provider, "name", None),
            trace_id=request.trace_id,
        )
