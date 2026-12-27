"""Deterministic mock-agent harness for P1/P2 v3 coordination tests."""
from tests.v3.support.faults import DeterministicFaultInjector, FaultDecision
from tests.v3.support.mock_agents import (
    ConflictAgent,
    CrashAgent,
    MalformedAgent,
    ReviewerAgent,
    ScopeEscalationAgent,
    ScriptedAgent,
    SlowAgent,
    action_result,
    failed_result,
    make_descriptor,
)
from tests.v3.support.models import (
    AggregateInput,
    EscalationInput,
    EscalationOutput,
    ReviewInput,
    ReviewOutput,
    ReviewProducerInput,
    StageInput,
    TextInput,
    TextOutput,
    ValidatorInput,
)
from tests.v3.support.runtime import DeterministicIdFactory, FakeClock

__all__ = [
    "AggregateInput",
    "ConflictAgent",
    "CrashAgent",
    "DeterministicFaultInjector",
    "DeterministicIdFactory",
    "EscalationInput",
    "EscalationOutput",
    "FakeClock",
    "FaultDecision",
    "MalformedAgent",
    "ReviewInput",
    "ReviewOutput",
    "ReviewProducerInput",
    "ReviewerAgent",
    "ScopeEscalationAgent",
    "ScriptedAgent",
    "SlowAgent",
    "StageInput",
    "TextInput",
    "TextOutput",
    "ValidatorInput",
    "action_result",
    "failed_result",
    "make_descriptor",
]
