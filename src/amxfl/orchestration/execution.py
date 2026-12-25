"""Bounded agent invocation with explicit typed error envelopes."""
from __future__ import annotations

import asyncio
import time

from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext
from amxfl.core.contracts import AgentError, AgentRequest, AgentResponse, TokenUsage
from amxfl.core.errors import FailureCode


def _error_code(exc: Exception) -> str:
    failure_code = getattr(exc, "failure_code", None)
    if isinstance(failure_code, FailureCode):
        return failure_code.value
    if isinstance(failure_code, str):
        return failure_code
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    return FailureCode.AGENT_ERROR.value


async def invoke_agent(
    agent: BaseAgent,
    request: AgentRequest,
    context: AgentContext,
    *,
    timeout_s: float | None = None,
) -> AgentResponse:
    """Run one agent with a timeout, converting exceptions to AgentResponse errors."""
    started = time.perf_counter()
    effective_timeout = timeout_s if timeout_s is not None else agent.config.timeout_s
    try:
        response = await asyncio.wait_for(
            agent.execute(request, context),
            timeout=effective_timeout,
        )
    except (asyncio.TimeoutError, TimeoutError):
        return AgentResponse(
            request_id=request.request_id,
            agent_id=agent.agent_id,
            agent_version=agent.version,
            status="error",
            error=AgentError(
                code=FailureCode.AGENT_TIMEOUT.value,
                message=f"Agent timed out after {effective_timeout}s",
                retryable=True,
            ),
            latency_ms=(time.perf_counter() - started) * 1000.0,
            usage=TokenUsage(),
            provider=getattr(agent.provider, "name", None),
            trace_id=request.trace_id,
        )
    except Exception as exc:
        return AgentResponse(
            request_id=request.request_id,
            agent_id=agent.agent_id,
            agent_version=agent.version,
            status="error",
            error=AgentError(
                code=_error_code(exc),
                message=str(exc) or type(exc).__name__,
                retryable=bool(getattr(exc, "retryable", False)),
                details={"error_type": type(exc).__name__},
            ),
            latency_ms=(time.perf_counter() - started) * 1000.0,
            usage=TokenUsage(),
            provider=getattr(agent.provider, "name", None),
            trace_id=request.trace_id,
        )
    # Measured latency is always normalized to the orchestrator's envelope.
    measured = (time.perf_counter() - started) * 1000.0
    return response.model_copy(
        update={
            "request_id": request.request_id,
            "trace_id": request.trace_id,
            "latency_ms": max(measured, 0.0),
        }
    )
