"""Exit-criterion contract: add and execute an agent without modifying core."""
from __future__ import annotations

import pytest
from pydantic import BaseModel

from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentRequest,
    AgentResponse,
)
from amxfl.core.registry import AgentRegistry
from amxfl.core.state import SessionState


class ExternalOutput(BaseModel):
    answer: str


class ExternalAgent(BaseAgent):
    """Defined entirely outside amxfl core."""

    agent_id = "external-demo"
    version = "0.1.0"
    capabilities = AgentCapabilities(
        roles=("tutor",),
        input_models=("AgentRequest",),
        output_models=("ExternalOutput",),
        requires_provider=False,
    )
    output_model = ExternalOutput

    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        out = {"answer": f"echo:{request.payload.get('text', '')}"}
        return AgentResponse(
            request_id=request.request_id,
            agent_id=self.agent_id,
            agent_version=self.version,
            status="ok",
            output=out,
            latency_ms=0.1,
            trace_id=request.trace_id,
        )


@pytest.mark.asyncio
async def test_register_and_execute_external_agent_without_core_changes() -> None:
    registry = AgentRegistry()
    agent = ExternalAgent(AgentConfig(agent_id="external-demo", version="0.1.0"))
    registry.register(agent)
    resolved = registry.find_by_role("tutor")[0]
    assert resolved is agent

    request = AgentRequest(
        session_id="s1",
        turn_id="t1",
        task="echo",
        payload={"text": "hello"},
        trace_id="tr1",
    )
    context = AgentContext(
        trace_id="tr1",
        session=SessionState(
            session_id="s1",
            environment="test",
            learning_objective="x",
            activity="discussion",
        ),
    )
    response = await resolved.execute(request, context)
    assert response.status == "ok"
    assert resolved.validate_output(response.output).valid
    assert response.output["answer"] == "echo:hello"
