from __future__ import annotations

import pytest

from amxfl.coordination import PermittedScope, TraceEventType
from tests.v3.support import (
    CrashAgent,
    DeterministicFaultInjector,
    DeterministicIdFactory,
    FakeClock,
    MalformedAgent,
    ScopeEscalationAgent,
    SlowAgent,
    make_descriptor,
)
from tests.v3.support.harness import make_runtime
from tests.v3.test_coordination_protocols import BUDGET, SCOPE, _spec

DESCRIPTOR_SCOPE = PermittedScope(state_scopes=("session",), actions=("notify",))


async def test_harness_agent_fault_variants_are_handled_fail_closed() -> None:
    _, registry, manager = make_runtime()
    malformed = MalformedAgent(
        agent_id="malformed",
        descriptor=make_descriptor(
            "malformed",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=DESCRIPTOR_SCOPE,
        ),
    )
    crashing = CrashAgent(
        agent_id="crash",
        descriptor=make_descriptor(
            "crash",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=DESCRIPTOR_SCOPE,
        ),
        message="sensitive details should not leak",
    )
    registry.register(malformed)
    registry.register(crashing)

    malformed_result = await manager.run_sequential(
        steps=[_spec("malformed", "malformed")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert malformed_result.status == "failed"
    assert malformed_result.failure is not None
    assert malformed_result.failure.code == "contract_validation_error"
    assert TraceEventType.RESULT_REJECTED in [e.event_type for e in malformed_result.trace.events]

    crash_result = await manager.run_sequential(
        steps=[_spec("crash", "crash")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert crash_result.status == "failed"
    assert crash_result.failure is not None
    assert crash_result.failure.code == "agent_exception"
    assert "sensitive" not in crash_result.failure.message


async def test_scope_escalation_agent_rejects_forbidden_state_proposal() -> None:
    _, registry, manager = make_runtime()
    escalation = ScopeEscalationAgent(
        agent_id="state_escalation",
        descriptor=make_descriptor(
            "state_escalation",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=PermittedScope(
                state_scopes=("session", "learner"), actions=("notify",)
            ),
            side_effect_class="state_proposal",
        ),
        state_scope="learner",
    )
    registry.register(escalation)

    result = await manager.run_sequential(
        steps=[_spec("state_escalation", "state_escalation")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert result.status == "failed"
    assert result.failure is not None
    assert result.failure.code == "contract_validation_error"
    assert TraceEventType.RESULT_REJECTED in [e.event_type for e in result.trace.events]


async def test_slow_agent_runs_under_parallel_protocol() -> None:
    _, registry, manager = make_runtime()
    slow = SlowAgent(
        agent_id="slow",
        descriptor=make_descriptor(
            "slow",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
            permitted_scope=DESCRIPTOR_SCOPE,
        ),
        delay_seconds=0.001,
        output={"text": "done"},
    )
    registry.register(slow)
    result = await manager.run_sequential(
        steps=[_spec("slow", "slow")],
        budget=BUDGET,
        permitted_scope=SCOPE,
    )
    assert result.status == "completed"
    assert result.output == {"text": "done"}


def test_deterministic_runtime_helpers() -> None:
    ids = DeterministicIdFactory()
    assert ids("task") == "task_0001"
    assert ids("task") == "task_0002"
    clock = FakeClock(start_ms=100)
    assert clock.advance(25) == 125
    assert clock.monotonic_ms == 125
    with pytest.raises(ValueError):
        clock.advance(-1)


def test_fault_injector_is_seed_deterministic_and_fail_closed() -> None:
    first = DeterministicFaultInjector.from_seed(
        seed=7, targets=["dispatch", "result"], failure_rate=0.5, horizon=16
    )
    second = DeterministicFaultInjector.from_seed(
        seed=7, targets=["dispatch", "result"], failure_rate=0.5, horizon=16
    )
    assert first.schedule == second.schedule
    assert first.action_for(target="dispatch", event_index=0) == second.action_for(
        target="dispatch", event_index=0
    )
    assert DeterministicFaultInjector().action_for(target="dispatch", event_index=0) is None
    empty = DeterministicFaultInjector.from_seed(
        seed=1, targets=["dispatch"], failure_rate=0.0, horizon=5
    )
    assert not empty.should_fail(target="dispatch", event_index=0)
    with pytest.raises(ValueError):
        DeterministicFaultInjector.from_seed(
            seed=1, targets=["dispatch"], failure_rate=1.5
        )
