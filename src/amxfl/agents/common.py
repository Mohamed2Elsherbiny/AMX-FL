"""Shared provider/model handling for structured pedagogical agents."""
from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ValidationError

from amxfl.core.agent import BaseAgent
from amxfl.core.contracts import AgentError, AgentRequest, AgentResponse
from amxfl.core.errors import ConfigurationError, FailureCode
from amxfl.providers.base import ChatMessage, CompletionRequest


def require_model_settings(config_parameters: dict[str, Any]) -> tuple[str, float, int | None]:
    """Read and validate provider-neutral model settings from AgentConfig."""
    model = config_parameters.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ConfigurationError(
            "Agent config parameters must include a non-empty 'model' string"
        )
    raw_temperature = config_parameters.get("temperature", 0.0)
    if (
        isinstance(raw_temperature, bool)
        or not isinstance(raw_temperature, (int, float))
        or not 0.0 <= float(raw_temperature) <= 2.0
    ):
        raise ConfigurationError("'temperature' must be a number in [0, 2]")
    raw_max_tokens = config_parameters.get("max_tokens")
    if raw_max_tokens is not None and (
        isinstance(raw_max_tokens, bool)
        or not isinstance(raw_max_tokens, int)
        or raw_max_tokens <= 0
    ):
        raise ConfigurationError("'max_tokens' must be a positive integer when set")
    return model.strip(), float(raw_temperature), raw_max_tokens


async def complete_structured(
    agent: BaseAgent,
    request: AgentRequest,
    *,
    messages: Sequence[ChatMessage],
    output_model: type[BaseModel],
    model: str,
    temperature: float,
    max_tokens: int | None,
) -> AgentResponse:
    """Call the configured provider and validate strict JSON output."""
    if agent.provider is None:  # guarded by BaseAgent, kept for clarity
        raise ConfigurationError(f"Agent {agent.agent_id!r} requires a model provider")
    started = time.perf_counter()
    try:
        completion = await agent.provider.complete(
            CompletionRequest(
                model=model,
                messages=tuple(messages),
                temperature=temperature,
                max_tokens=max_tokens,
            )
        )
    except Exception as exc:
        latency_ms = (time.perf_counter() - started) * 1000.0
        failure_code = getattr(exc, "failure_code", None)
        code = getattr(failure_code, "value", failure_code)
        if not isinstance(code, str) or not code:
            code = getattr(exc, "code", None)
        if not isinstance(code, str) or not code:
            code = FailureCode.AGENT_ERROR.value
        return AgentResponse(
            request_id=request.request_id,
            agent_id=agent.agent_id,
            agent_version=agent.version,
            status="error",
            error=AgentError(
                code=code,
                message=str(exc) or type(exc).__name__,
                retryable=bool(getattr(exc, "retryable", False)),
                details={"error_type": type(exc).__name__},
            ),
            latency_ms=latency_ms,
            provider=getattr(agent.provider, "name", None),
            model=model,
            trace_id=request.trace_id,
        )
    latency_ms = (time.perf_counter() - started) * 1000.0

    def _error(code: str, message: str, *, retryable: bool) -> AgentResponse:
        return AgentResponse(
            request_id=request.request_id,
            agent_id=agent.agent_id,
            agent_version=agent.version,
            status="error",
            error=AgentError(code=code, message=message, retryable=retryable),
            latency_ms=latency_ms,
            usage=completion.usage,
            provider=completion.provider,
            model=completion.model,
            trace_id=request.trace_id,
        )

    try:
        payload = json.loads(completion.content)
    except json.JSONDecodeError as exc:
        return _error(
            FailureCode.AGENT_SCHEMA_INVALID.value,
            f"Provider output is not valid JSON: {exc.msg}",
            retryable=True,
        )
    if not isinstance(payload, dict):
        return _error(
            FailureCode.AGENT_SCHEMA_INVALID.value,
            "Provider output must be a JSON object",
            retryable=True,
        )
    try:
        output_model.model_validate(payload)
    except ValidationError as exc:
        fields = sorted(
            {
                str(error["loc"][0])
                for error in exc.errors()
                if error.get("loc")
            }
        )
        return _error(
            FailureCode.AGENT_SCHEMA_INVALID.value,
            f"Provider output failed {output_model.__name__} validation for fields: "
            f"{', '.join(fields) or 'unknown'}",
            retryable=True,
        )
    return AgentResponse(
        request_id=request.request_id,
        agent_id=agent.agent_id,
        agent_version=agent.version,
        status="ok",
        output=payload,
        latency_ms=latency_ms,
        usage=completion.usage,
        provider=completion.provider,
        model=completion.model,
        trace_id=request.trace_id,
    )
