"""Capability registry and fail-closed capability discovery."""
from __future__ import annotations

from dataclasses import dataclass

from amxfl.coordination.agent import CapabilityAgent
from amxfl.coordination.descriptors import CapabilityDescriptor
from amxfl.coordination.errors import (
    AmbiguousCapabilityError,
    CapabilityNotFoundError,
    CoordinationError,
)
from amxfl.core.errors import DuplicateAgentError


@dataclass(frozen=True)
class RegisteredCapability:
    """A registered agent bound to its immutable capability descriptor."""

    descriptor: CapabilityDescriptor
    agent: CapabilityAgent


class CapabilityRegistry:
    """In-memory descriptor registry with explicit version/contract matching."""

    def __init__(self) -> None:
        self._entries: dict[str, RegisteredCapability] = {}

    def register(self, agent: CapabilityAgent) -> None:
        agent_id = getattr(agent, "agent_id", None)
        if not isinstance(agent_id, str) or not agent_id:
            raise CoordinationError("Agent must define a non-empty agent_id")
        if not isinstance(getattr(agent, "version", None), str):
            raise CoordinationError("Agent must define a string version")
        descriptor = getattr(agent, "descriptor", None)
        if not isinstance(descriptor, CapabilityDescriptor):
            raise CoordinationError(
                "Agent must declare a CapabilityDescriptor before registration",
                details={"agent_id": agent_id},
            )
        if agent_id in self._entries:
            raise DuplicateAgentError(f"Agent {agent_id!r} is already registered")
        self._entries[agent_id] = RegisteredCapability(descriptor=descriptor, agent=agent)

    def unregister(self, agent_id: str) -> None:
        if agent_id not in self._entries:
            raise CapabilityNotFoundError(
                f"Agent {agent_id!r} is not registered",
                details={"agent_id": agent_id},
            )
        del self._entries[agent_id]

    def get(self, agent_id: str) -> RegisteredCapability:
        try:
            return self._entries[agent_id]
        except KeyError as exc:
            raise CapabilityNotFoundError(
                f"Agent {agent_id!r} is not registered",
                details={"agent_id": agent_id},
            ) from exc

    def list_capabilities(self) -> tuple[CapabilityDescriptor, ...]:
        return tuple(
            entry.descriptor
            for entry in sorted(self._entries.values(), key=lambda item: item.agent.agent_id)
        )

    def discover(
        self,
        *,
        capability_id: str,
        capability_version: str,
        input_contract: str | None = None,
        output_contract: str | None = None,
    ) -> tuple[RegisteredCapability, ...]:
        matches = []
        for entry in self._entries.values():
            descriptor = entry.descriptor
            if descriptor.capability_id != capability_id:
                continue
            if descriptor.capability_version != capability_version:
                continue
            if input_contract is not None and descriptor.input_contract != input_contract:
                continue
            if output_contract is not None and descriptor.output_contract != output_contract:
                continue
            matches.append(entry)
        return tuple(sorted(matches, key=lambda item: item.agent.agent_id))

    def resolve(
        self,
        *,
        capability_id: str,
        capability_version: str,
        input_contract: str | None = None,
        output_contract: str | None = None,
        explicit_agent_id: str | None = None,
    ) -> RegisteredCapability:
        """Resolve exactly one capable agent or fail closed."""
        request = {
            "capability_id": capability_id,
            "capability_version": capability_version,
            "input_contract": input_contract,
            "output_contract": output_contract,
        }
        if explicit_agent_id is not None:
            entry = self.get(explicit_agent_id)
            descriptor = entry.descriptor
            if (
                descriptor.capability_id != capability_id
                or descriptor.capability_version != capability_version
                or (input_contract is not None and descriptor.input_contract != input_contract)
                or (
                    output_contract is not None
                    and descriptor.output_contract != output_contract
                )
            ):
                raise CapabilityNotFoundError(
                    f"Agent {explicit_agent_id!r} does not satisfy the requested capability",
                    details={**request, "agent_id": explicit_agent_id},
                )
            return entry

        matches = self.discover(
            capability_id=capability_id,
            capability_version=capability_version,
            input_contract=input_contract,
            output_contract=output_contract,
        )
        if not matches:
            raise CapabilityNotFoundError(
                "No registered agent satisfies the requested capability",
                details=request,
            )
        if len(matches) > 1:
            raise AmbiguousCapabilityError(
                "Multiple registered agents satisfy the requested capability; bind one explicitly",
                details={
                    **request,
                    "candidates": [item.agent.agent_id for item in matches],
                },
            )
        return matches[0]
