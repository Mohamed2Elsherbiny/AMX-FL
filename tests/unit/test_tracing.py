from __future__ import annotations

import json

import pytest

from amxfl.core.contracts import AgentError
from amxfl.core.context import AgentContext
from amxfl.core.contracts import AgentCapabilities, AgentConfig, AgentRequest, AgentResponse
from amxfl.core.agent import BaseAgent
from amxfl.observability.tracing import (
    InMemoryTraceSink,
    JsonlTraceSink,
    TraceBuilder,
    canonical_hash,
)
from amxfl.orchestration.execution import invoke_agent
from amxfl.orchestration.recovery import RecoveryPolicy


def test_canonical_hash_is_stable_across_key_order() -> None:
    first = canonical_hash({"b": 2, "a": [1, {"c": 3}]})
    second = canonical_hash({"a": [1, {"c": 3}], "b": 2})
    assert first == second
    assert len(first) == 64
    assert canonical_hash({"a": 1}) != canonical_hash({"a": 2})


def test_trace_builder_accumulates_ordered_steps_and_metadata() -> None:
    builder = TraceBuilder(
        trace_id="tr1",
        session_id="s1",
        turn_id="t1",
        engine_version="0.1.0",
        policy_version="1.0.0",
        taxonomy_version="1.0.0",
        config_hash="abc",
    )
    builder.add_step(name="append_learner_turn", kind="state", status="ok")
    builder.add_step(
        name="moderator_assessment",
        kind="agent",
        status="failed",
        agent_id="moderator",
        agent_version="1.0.0",
        error_code="agent_timeout",
    )
    trace = builder.finish(outcome_status="failed")
    assert trace.trace_id == "tr1"
    assert trace.config_hash == "abc"
    assert [step.name for step in trace.steps] == [
        "append_learner_turn",
        "moderator_assessment",
    ]
    assert trace.steps[1].error_code == "agent_timeout"
    assert trace.outcome_status == "failed"
    dumped = trace.model_dump_json()
    assert "raw learner text" not in dumped


@pytest.mark.asyncio
async def test_in_memory_and_jsonl_sinks_write_traces(tmp_path) -> None:
    builder = TraceBuilder(
        trace_id="tr1",
        session_id="s1",
        turn_id="t1",
        engine_version="0.1.0",
        policy_version="1.0.0",
        taxonomy_version="1.0.0",
        config_hash="abc",
    )
    trace = builder.finish(outcome_status="completed")

    memory = InMemoryTraceSink()
    await memory.write(trace)
    assert memory.traces == [trace]

    path = tmp_path / "traces" / "trace.jsonl"
    sink = JsonlTraceSink(path)
    await sink.write(trace)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["trace_id"] == "tr1"


class _ExplodingAgent(BaseAgent):
    agent_id = "exploding"
    version = "1.0.0"
    capabilities = AgentCapabilities(
        roles=("test",),
        input_models=("AgentRequest",),
        output_models=("dict",),
        requires_provider=False,
    )
    output_model = None

    async def execute(self, request: AgentRequest, context: AgentContext) -> AgentResponse:
        from amxfl.providers.base import ProviderRateLimitError

        raise ProviderRateLimitError("slow down", status_code=429)


@pytest.mark.asyncio
async def test_invoke_agent_maps_provider_error_to_typed_envelope() -> None:
    from amxfl.core.state import SessionState

    agent = _ExplodingAgent(AgentConfig(agent_id="exploding", version="1.0.0"))
    request = AgentRequest(
        session_id="s1",
        turn_id="t1",
        task="test",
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
    response = await invoke_agent(agent, request, context)
    assert response.status == "error"
    assert response.error is not None
    assert response.error.code == "provider_rate_limited"
    assert response.error.retryable is True


def test_recovery_policy_retry_repair_fallback_abort_paths() -> None:
    from amxfl.policies.interventions import load_default_catalog

    catalog = load_default_catalog()
    policy = RecoveryPolicy(max_attempts=2)

    retry = policy.plan(
        AgentError(code="provider_timeout", message="timeout", retryable=True),
        attempt=1,
    )
    assert retry.action == "retry"

    repair = policy.plan(
        AgentError(code="agent_schema_invalid", message="bad schema", retryable=True),
        attempt=1,
    )
    assert repair.action == "repair"

    validation_fallback = policy.plan(
        AgentError(code="response_validation_failed", message="leaked", retryable=False),
        attempt=1,
        intervention=catalog.get("rar.reflective_questioning"),
        verdict="fallback",
    )
    assert validation_fallback.action == "fallback"
    assert validation_fallback.next_intervention_id == "rar.conceptual_hint"

    abort = policy.plan(
        AgentError(code="provider_auth_failed", message="auth", retryable=False),
        attempt=1,
        intervention=catalog.get("rar.reflective_questioning"),
    )
    assert abort.action == "abort"
