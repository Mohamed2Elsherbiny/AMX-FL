"""Advisory pedagogical evaluator agent with a strict output contract."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from amxfl.agents.common import complete_structured, require_model_settings
from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentRequest,
    AgentResponse,
    StrictModel,
    new_id,
)
from amxfl.providers.base import ChatMessage, ModelProvider


class PedagogicalEvaluation(StrictModel):
    """Structured advisory evaluation; deterministic validation remains authoritative."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    evaluation_id: str = Field(default_factory=lambda: new_id("peval"))
    intervention_id: str
    intervention_alignment: float = Field(ge=0.0, le=1.0)
    assistance_appropriateness: float = Field(ge=0.0, le=1.0)
    answer_safety: float = Field(ge=0.0, le=1.0)
    evidence_fidelity: float | None = Field(default=None, ge=0.0, le=1.0)
    compliant: bool
    flags: tuple[str, ...] = ()
    rationale: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    evaluator_version: str = "1.0.0"


class PedagogicalEvaluator(BaseAgent):
    """Evaluate validated responses against the intended intervention."""

    agent_id = "pedagogical_evaluator"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("pedagogical_evaluator",),
        input_models=("AgentRequest",),
        output_models=("PedagogicalEvaluation",),
        requires_provider=True,
    )
    output_model = PedagogicalEvaluation
    prompt_version = "1.0.0"

    def __init__(
        self,
        config: AgentConfig,
        provider: ModelProvider | None = None,
    ) -> None:
        super().__init__(config, provider)
        (
            self.model,
            self.temperature,
            self.max_tokens,
        ) = require_model_settings(config.parameters)

    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        from amxfl.agents.prompts import EVALUATOR_PROMPT_VERSION, build_evaluator_messages

        assert EVALUATOR_PROMPT_VERSION == self.prompt_version
        system_prompt, user_prompt = build_evaluator_messages(request, context)
        return await complete_structured(
            self,
            request,
            messages=(
                ChatMessage(role="system", content=system_prompt),
                ChatMessage(role="user", content=user_prompt),
            ),
            output_model=PedagogicalEvaluation,
            model=self.model,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
