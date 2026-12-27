"""Provider-backed Learning Tutor constrained to the selected intervention."""
from __future__ import annotations

from amxfl.agents.common import complete_structured, require_model_settings
from amxfl.agents.prompts import TUTOR_PROMPT_VERSION, build_tutor_messages
from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentRequest,
    AgentResponse,
    GeneratedResponse,
)
from amxfl.providers.base import ChatMessage, ModelProvider


class LearningTutor(BaseAgent):
    """Generate intervention-aligned pedagogical responses for validation."""

    agent_id = "learning_tutor"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("tutor",),
        input_models=("AgentRequest",),
        output_models=("GeneratedResponse",),
        requires_provider=True,
    )
    output_model = GeneratedResponse
    prompt_version = TUTOR_PROMPT_VERSION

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
        system_prompt, user_prompt = build_tutor_messages(request, context)
        return await complete_structured(
            self,
            request,
            messages=(
                ChatMessage(role="system", content=system_prompt),
                ChatMessage(role="user", content=user_prompt),
            ),
            output_model=GeneratedResponse,
            model=self.model,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
