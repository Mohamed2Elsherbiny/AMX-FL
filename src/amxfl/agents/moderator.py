"""Provider-backed RAR moderator agent producing schema-validated assessments."""
from __future__ import annotations

from amxfl.agents.common import complete_structured, require_model_settings
from amxfl.agents.prompts import MODERATOR_PROMPT_VERSION, build_moderator_messages
from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentRequest,
    AgentResponse,
)
from amxfl.policies.models import SituationAssessment
from amxfl.providers.base import ChatMessage, ModelProvider


class RARModerator(BaseAgent):
    """Assess situations and recommend interventions; never own policy/control."""

    agent_id = "rar_moderator"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("moderator",),
        input_models=("AgentRequest",),
        output_models=("SituationAssessment",),
        requires_provider=True,
    )
    output_model = SituationAssessment
    prompt_version = MODERATOR_PROMPT_VERSION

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
        system_prompt, user_prompt = build_moderator_messages(request, context)
        return await complete_structured(
            self,
            request,
            messages=(
                ChatMessage(role="system", content=system_prompt),
                ChatMessage(role="user", content=user_prompt),
            ),
            output_model=SituationAssessment,
            model=self.model,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
