"""Capability-agent interface for v3 coordination."""
from __future__ import annotations

from abc import ABC, abstractmethod

from amxfl.coordination.contracts import AgentResult, TaskContract
from amxfl.coordination.descriptors import CapabilityDescriptor
from amxfl.state.views import ScopedContext


class CapabilityAgent(ABC):
    """A bounded capability provider invoked by the coordinator.

    Agents receive only an immutable task contract and scoped context, and return a
    structured result envelope. They never receive a state store, event bus, peer agent
    handle, or workflow lifecycle API.
    """

    agent_id: str
    version: str
    descriptor: CapabilityDescriptor

    @abstractmethod
    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        """Execute one bounded task and return a validated result envelope."""
