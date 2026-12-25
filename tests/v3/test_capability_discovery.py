from __future__ import annotations

import pytest

from amxfl.coordination import (
    AmbiguousCapabilityError,
    CapabilityNotFoundError,
    CapabilityRegistry,
    CoordinationError,
    PermittedScope,
)
from amxfl.core.errors import DuplicateAgentError
from tests.v3.support import ScriptedAgent, make_descriptor


def _descriptor(capability: str = "analyse", version: str = "1.0.0"):
    return make_descriptor(
        capability,
        capability_version=version,
        input_contract="text.in.v1",
        output_contract="text.out.v1",
        permitted_scope=PermittedScope(state_scopes=("session",)),
    )


def test_register_and_discover_by_capability_version_and_contracts() -> None:
    registry = CapabilityRegistry()
    a1 = ScriptedAgent(agent_id="a1", descriptor=_descriptor())
    a2 = ScriptedAgent(
        agent_id="a2",
        descriptor=make_descriptor(
            "analyse",
            capability_version="2.0.0",
            input_contract="text.in.v1",
            output_contract="text.out.v1",
        ),
    )
    registry.register(a1)
    registry.register(a2)

    assert [item.agent.agent_id for item in registry.discover(
        capability_id="analyse", capability_version="1.0.0"
    )] == ["a1"]
    assert [item.agent.agent_id for item in registry.discover(
        capability_id="analyse", capability_version="2.0.0"
    )] == ["a2"]
    assert registry.discover(
        capability_id="analyse",
        capability_version="1.0.0",
        input_contract="other.in",
    ) == ()
    assert len(registry.list_capabilities()) == 2


def test_registration_rejects_duplicates_and_bad_descriptors() -> None:
    registry = CapabilityRegistry()
    registry.register(ScriptedAgent(agent_id="a1", descriptor=_descriptor()))
    with pytest.raises(DuplicateAgentError):
        registry.register(ScriptedAgent(agent_id="a1", descriptor=_descriptor()))

    class MissingDescriptor:
        agent_id = "bad"
        version = "1.0.0"

        async def execute(self, task, context):  # pragma: no cover - not executed
            raise AssertionError

    with pytest.raises(CoordinationError):
        registry.register(MissingDescriptor())  # type: ignore[arg-type]


def test_discovery_is_fail_closed_on_absence_and_ambiguity() -> None:
    registry = CapabilityRegistry()
    with pytest.raises(CapabilityNotFoundError):
        registry.resolve(capability_id="missing", capability_version="1.0.0")

    registry.register(ScriptedAgent(agent_id="a1", descriptor=_descriptor()))
    registry.register(ScriptedAgent(agent_id="a2", descriptor=_descriptor()))
    with pytest.raises(AmbiguousCapabilityError) as exc_info:
        registry.resolve(capability_id="analyse", capability_version="1.0.0")
    assert exc_info.value.details["candidates"] == ["a1", "a2"]

    selected = registry.resolve(
        capability_id="analyse",
        capability_version="1.0.0",
        explicit_agent_id="a2",
    )
    assert selected.agent.agent_id == "a2"

    with pytest.raises(CapabilityNotFoundError):
        registry.resolve(
            capability_id="analyse",
            capability_version="9.9.9",
            explicit_agent_id="a2",
        )
    with pytest.raises(CapabilityNotFoundError):
        registry.resolve(
            capability_id="analyse",
            capability_version="1.0.0",
            explicit_agent_id="absent",
        )
