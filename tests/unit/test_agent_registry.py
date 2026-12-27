from __future__ import annotations

from pydantic import BaseModel

from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentError,
    AgentRequest,
    AgentResponse,
)
from amxfl.core.errors import (
    AgentNotFoundError,
    ConfigurationError,
    DuplicateAgentError,
    RoleResolutionError,
)
from amxfl.core.registry import AgentRegistry
from amxfl.core.state import SessionState
from amxfl.providers.base import ChatMessage, CompletionRequest
from amxfl.providers.fake import FakeProvider


class EchoOutput(BaseModel):
    echo: str


class EchoAgent(BaseAgent):
    agent_id = "echo"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("echo",),
        input_models=("AgentRequest",),
        output_models=("EchoOutput",),
        requires_provider=True,
    )
    output_model = EchoOutput

    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        assert self.provider is not None
        completion = await self.provider.complete(
            CompletionRequest(
                model="fake-model",
                messages=(
                    ChatMessage(role="user", content=request.payload.get("text", "")),
                ),
            )
        )
        out = {"echo": completion.content}
        validation = self.validate_output(out)
        if not validation.valid:
            return self.make_error_response(
                request,
                AgentError(code="agent_schema_invalid", message="; ".join(validation.errors)),
            )
        return AgentResponse(
            request_id=request.request_id,
            agent_id=self.agent_id,
            agent_version=self.version,
            status="ok",
            output=out,
            latency_ms=1.0,
            provider=completion.provider,
            model=completion.model,
            trace_id=request.trace_id,
        )


def _context() -> AgentContext:
    return AgentContext(
        trace_id="tr1",
        session=SessionState(
            session_id="s1",
            environment="test",
            learning_objective="x",
            activity="discussion",
        ),
    )


def _request() -> AgentRequest:
    return AgentRequest(
        session_id="s1",
        turn_id="t1",
        task="echo",
        payload={"text": "hello"},
        trace_id="tr1",
    )


def test_config_must_match_agent_identity() -> None:
    bad = AgentConfig(agent_id="wrong", version="1.0.0")
    try:
        EchoAgent(bad, FakeProvider())
    except ConfigurationError:
        pass
    else:
        raise AssertionError("expected ConfigurationError")
    bad_version = AgentConfig(agent_id="echo", version="9.9.9")
    try:
        EchoAgent(bad_version, FakeProvider())
    except ConfigurationError:
        pass
    else:
        raise AssertionError("expected ConfigurationError for version mismatch")


def test_requiring_provider_rejects_missing_provider() -> None:
    config = AgentConfig(agent_id="echo", version="1.0.0")
    try:
        EchoAgent(config)
    except ConfigurationError:
        pass
    else:
        raise AssertionError("expected ConfigurationError when provider missing")


def test_validate_output_reports_errors() -> None:
    agent = EchoAgent(AgentConfig(agent_id="echo", version="1.0.0"), FakeProvider())
    assert agent.validate_output({"echo": "ok"}).valid
    bad = agent.validate_output({})
    assert not bad.valid
    assert bad.errors


def test_registry_duplicate_and_role_resolution() -> None:
    registry = AgentRegistry()
    agent = EchoAgent(AgentConfig(agent_id="echo", version="1.0.0"), FakeProvider())
    registry.register(agent)
    assert "echo" in registry
    assert len(registry) == 1
    assert registry.get("echo") is agent
    assert registry.find_by_role("echo") == (agent,)
    assert registry.list_descriptors()[0].agent_id == "echo"

    try:
        registry.register(agent)
    except DuplicateAgentError:
        pass
    else:
        raise AssertionError("expected DuplicateAgentError")

    try:
        registry.get("missing")
    except AgentNotFoundError:
        pass
    else:
        raise AssertionError("expected AgentNotFoundError")

    try:
        registry.find_by_role("missing-role")
    except RoleResolutionError:
        pass
    else:
        raise AssertionError("expected RoleResolutionError")

    registry.unregister("echo")
    assert "echo" not in registry


async def _execute_echo() -> AgentResponse:
    provider = FakeProvider(["hi"])
    agent = EchoAgent(AgentConfig(agent_id="echo", version="1.0.0"), provider)
    return await agent.execute(_request(), _context())


def test_agent_execution_returns_validated_envelope() -> None:
    import asyncio

    response = asyncio.run(_execute_echo())
    assert response.status == "ok"
    assert response.output == {"echo": "hi"}
    assert response.agent_id == "echo"
