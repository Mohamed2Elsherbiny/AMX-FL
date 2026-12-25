"""Scriptable, deterministic capability agents for P1 tests (no network/models)."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable, Sequence
from typing import Any

from amxfl.coordination import (
    ActionRequest,
    AgentResult,
    CapabilityAgent,
    CapabilityDescriptor,
    PermittedScope,
    ReviewVerdict,
    SideEffectClass,
    StateChangeProposal,
    TaskContract,
)
from amxfl.core.contracts import Provenance
from amxfl.state.views import ScopedContext

Handler = Callable[[TaskContract, ScopedContext], Any]
ScriptItem = dict[str, Any] | AgentResult | Exception
Calls = list[tuple[TaskContract, ScopedContext]]


def make_descriptor(
    capability_id: str,
    *,
    capability_version: str = "1.0.0",
    input_contract: str,
    output_contract: str,
    permitted_scope: PermittedScope | None = None,
    side_effect_class: SideEffectClass = "none",
    supports_parallel: bool = True,
    deterministic: bool = True,
) -> CapabilityDescriptor:
    return CapabilityDescriptor(
        capability_id=capability_id,
        capability_version=capability_version,
        input_contract=input_contract,
        output_contract=output_contract,
        permitted_scope=permitted_scope or PermittedScope(),
        side_effect_class=side_effect_class,
        supports_parallel=supports_parallel,
        deterministic=deterministic,
    )


class ScriptedAgent(CapabilityAgent):
    """Returns queued script items or computes output from a handler."""

    def __init__(
        self,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        version: str = "1.0.0",
        script: Sequence[ScriptItem] | None = None,
        handler: Handler | None = None,
    ) -> None:
        self.agent_id = agent_id
        self.version = version
        self.descriptor = descriptor
        self._script: list[ScriptItem] = list(script or [])
        self._handler = handler
        self.calls: Calls = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append((task, context))
        if self._script:
            item: Any = self._script.pop(0)
        elif self._handler is not None:
            item = self._handler(task, context)
            if inspect.isawaitable(item):
                item = await item
        else:
            item = {}
        if isinstance(item, Exception):
            raise item
        if isinstance(item, AgentResult):
            return item
        return AgentResult(
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=self.agent_id,
            status="ok",
            output=item,
        )


def failed_result(
    agent_id: str,
    task: TaskContract,
    *,
    status: str = "failed",
    code: str = "mock_failure",
    message: str = "scripted failure",
) -> AgentResult:
    from amxfl.coordination import FailureInfo

    return AgentResult(
        task_id=task.task_id,
        attempt=task.attempt,
        agent_id=agent_id,
        status=status,  # type: ignore[arg-type]
        error=FailureInfo(code=code, message=message),
    )


def action_result(agent_id: str, task: TaskContract, action_id: str) -> AgentResult:
    return AgentResult(
        task_id=task.task_id,
        attempt=task.attempt,
        agent_id=agent_id,
        status="ok",
        output={"text": "requested action"},
        actions=(ActionRequest(action_id=action_id),),
    )


class SlowAgent(ScriptedAgent):
    """Sleeps before returning deterministic output (parallel/timing tests)."""

    def __init__(
        self,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        delay_seconds: float = 0.01,
        output: dict[str, Any] | None = None,
        version: str = "1.0.0",
    ) -> None:
        self.delay_seconds = delay_seconds

        async def handler(task: TaskContract, context: ScopedContext) -> dict[str, Any]:
            await asyncio.sleep(delay_seconds)
            if output is not None:
                return dict(output)
            return {"text": str(task.structured_input.get("text", ""))}

        super().__init__(agent_id=agent_id, descriptor=descriptor, version=version, handler=handler)


class MalformedAgent(ScriptedAgent):
    """Returns a raw payload instead of a typed AgentResult envelope."""

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append((task, context))
        return {"text": "missing result envelope"}  # type: ignore[return-value]


class ConflictAgent(ScriptedAgent):
    """Returns a fixed conclusion field for conflict-policy scenarios."""

    def __init__(
        self,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        value: Any,
        field: str = "text",
        version: str = "1.0.0",
    ) -> None:
        self.value = value
        self.field = field
        super().__init__(
            agent_id=agent_id,
            descriptor=descriptor,
            version=version,
            handler=lambda task, context: {field: value},
        )


class ReviewerAgent(ScriptedAgent):
    """Returns configured reviewer verdicts in order, repeating the last verdict."""

    def __init__(
        self,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        verdicts: Sequence[dict[str, Any] | ReviewVerdict],
        version: str = "1.0.0",
    ) -> None:
        if not verdicts:
            raise ValueError("ReviewerAgent requires at least one verdict")
        self._verdicts = [
            verdict.model_dump() if isinstance(verdict, ReviewVerdict) else dict(verdict)
            for verdict in verdicts
        ]
        self._index = 0

        def handler(task: TaskContract, context: ScopedContext) -> dict[str, Any]:
            index = min(self._index, len(self._verdicts) - 1)
            self._index += 1
            return dict(self._verdicts[index])

        super().__init__(agent_id=agent_id, descriptor=descriptor, version=version, handler=handler)


class CrashAgent(ScriptedAgent):
    """Raises a configured exception on execution."""

    def __init__(
        self,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        message: str = "scripted crash",
        version: str = "1.0.0",
    ) -> None:
        self._message = message
        super().__init__(agent_id=agent_id, descriptor=descriptor, version=version)

    async def execute(self, task: TaskContract, context: ScopedContext) -> AgentResult:
        self.calls.append((task, context))
        raise RuntimeError(self._message)


class ScopeEscalationAgent(ScriptedAgent):
    """Attempts a forbidden action or state proposal for negative validation tests."""

    def __init__(
        self,
        *,
        agent_id: str,
        descriptor: CapabilityDescriptor,
        action_id: str = "forbidden_action",
        state_scope: str | None = None,
        version: str = "1.0.0",
    ) -> None:
        self.action_id = action_id
        self.state_scope = state_scope

        def handler(task: TaskContract, context: ScopedContext) -> AgentResult:
            if state_scope is not None:
                proposal = StateChangeProposal(
                    task_id=task.task_id,
                    scope=state_scope,
                    expected_revision=0,
                    changes={"unsafe": True},
                    provenance=Provenance(
                        kind="system", source=agent_id, method="scope_escalation_mock"
                    ),
                )
                return AgentResult(
                    task_id=task.task_id,
                    attempt=task.attempt,
                    agent_id=agent_id,
                    status="ok",
                    output={"text": "proposed state"},
                    state_proposals=(proposal,),
                )
            return action_result(agent_id, task, action_id)

        super().__init__(agent_id=agent_id, descriptor=descriptor, version=version, handler=handler)
