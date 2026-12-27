"""Agent registry: registration, lookup, and role resolution."""
from __future__ import annotations

from amxfl.core.agent import BaseAgent
from amxfl.core.contracts import AgentCapabilities, StrictModel
from amxfl.core.errors import AgentNotFoundError, DuplicateAgentError, RoleResolutionError


class AgentDescriptor(StrictModel):
    """Serializable metadata about a registered agent."""

    agent_id: str
    version: str
    capabilities: AgentCapabilities


class AgentRegistry:
    """In-memory registry; core never imports concrete agents."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        if agent.agent_id in self._agents:
            raise DuplicateAgentError(f"Agent {agent.agent_id!r} is already registered")
        self._agents[agent.agent_id] = agent

    def unregister(self, agent_id: str) -> None:
        if agent_id not in self._agents:
            raise AgentNotFoundError(f"Agent {agent_id!r} is not registered")
        del self._agents[agent_id]

    def get(self, agent_id: str) -> BaseAgent:
        try:
            return self._agents[agent_id]
        except KeyError as exc:
            raise AgentNotFoundError(f"Agent {agent_id!r} is not registered") from exc

    def find_by_role(self, role: str) -> tuple[BaseAgent, ...]:
        matches = tuple(
            sorted(
                (a for a in self._agents.values() if role in a.capabilities.roles),
                key=lambda a: a.agent_id,
            )
        )
        if not matches:
            raise RoleResolutionError(f"No registered agent declares role {role!r}")
        return matches

    def list_descriptors(self) -> tuple[AgentDescriptor, ...]:
        return tuple(
            AgentDescriptor(
                agent_id=a.agent_id,
                version=a.version,
                capabilities=a.capabilities,
            )
            for a in sorted(self._agents.values(), key=lambda a: a.agent_id)
        )

    def __contains__(self, agent_id: object) -> bool:
        return agent_id in self._agents

    def __len__(self) -> int:
        return len(self._agents)
