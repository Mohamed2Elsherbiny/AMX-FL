"""Execution backend port, local async backend, attempt guard, and action broker."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal, NoReturn, Protocol

from pydantic import Field

from amxfl.coordination.agent import CapabilityAgent
from amxfl.coordination.contracts import ActionRequest, AgentResult, TaskContract
from amxfl.coordination.descriptors import CapabilityDescriptor
from amxfl.core.contracts import StrictModel
from amxfl.observability.tracing import canonical_hash
from amxfl.runtime.errors import (
    ActionDeniedError,
    ActionError,
    ActionHeldError,
    ExecutionCancelledError,
    ExecutionTimeoutError,
    ReplayMismatchError,
    StaleAttemptError,
)
from amxfl.runtime.journal import JournalEventDraft, JournalEventType, JournalPort
from amxfl.state.memory import ContentStore
from amxfl.state.views import ScopedContext


class ExecutionBackend(Protocol):
    """Port abstracting bounded agent invocation."""

    async def execute(
        self,
        *,
        agent: CapabilityAgent,
        task: TaskContract,
        context: ScopedContext,
        timeout_ms: int,
        cancel_event: asyncio.Event,
    ) -> AgentResult: ...


class LocalAsyncExecutionBackend:
    """In-process async invocation with deadline and cancellation propagation."""

    async def execute(
        self,
        *,
        agent: CapabilityAgent,
        task: TaskContract,
        context: ScopedContext,
        timeout_ms: int,
        cancel_event: asyncio.Event,
    ) -> AgentResult:
        if cancel_event.is_set():
            raise ExecutionCancelledError("Attempt cancelled before dispatch")
        if timeout_ms <= 0:
            raise ExecutionTimeoutError("Attempt deadline already exhausted")

        agent_task = asyncio.create_task(agent.execute(task, context))
        cancel_waiter = asyncio.create_task(cancel_event.wait())
        try:
            done, _ = await asyncio.wait(
                {agent_task, cancel_waiter},
                timeout=timeout_ms / 1000.0,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                agent_task.cancel()
                cancel_waiter.cancel()
                await asyncio.gather(agent_task, cancel_waiter, return_exceptions=True)
                raise ExecutionTimeoutError(
                    "Agent execution exceeded task deadline",
                    details={"deadline_ms": timeout_ms},
                )
            if cancel_event.is_set():
                agent_task.cancel()
                cancel_waiter.cancel()
                await asyncio.gather(agent_task, cancel_waiter, return_exceptions=True)
                raise ExecutionCancelledError("Agent execution was cancelled")
            cancel_waiter.cancel()
            await asyncio.gather(cancel_waiter, return_exceptions=True)
            try:
                return agent_task.result()
            except asyncio.CancelledError as exc:
                raise ExecutionCancelledError("Agent execution was cancelled") from exc
        except BaseException:
            if not agent_task.done():
                agent_task.cancel()
            if not cancel_waiter.done():
                cancel_waiter.cancel()
            await asyncio.gather(agent_task, cancel_waiter, return_exceptions=True)
            raise


class AttemptToken(StrictModel):
    """Unique token guarding acceptance of an attempt's result/completion."""

    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    generation: int = Field(ge=1)


class AttemptGuard:
    """Tracks active attempts and rejects stale/late completions."""

    def __init__(self) -> None:
        self._active: dict[tuple[str, str], AttemptToken] = {}
        self._cancelled: set[tuple[str, str, int]] = set()
        self._generation = 0

    def activate(self, *, run_id: str, task_id: str, attempt: int) -> AttemptToken:
        self._generation += 1
        token = AttemptToken(
            run_id=run_id,
            task_id=task_id,
            attempt=attempt,
            generation=self._generation,
        )
        self._active[(run_id, task_id)] = token
        return token

    def invalidate(self, token: AttemptToken) -> None:
        current = self._active.get((token.run_id, token.task_id))
        if current is not None and current.generation == token.generation:
            self._active.pop((token.run_id, token.task_id), None)
        self._cancelled.add((token.run_id, token.task_id, token.attempt))

    def cancel_key(self, *, run_id: str, task_id: str, attempt: int) -> None:
        self._cancelled.add((run_id, task_id, attempt))
        current = self._active.get((run_id, task_id))
        if current is not None and current.attempt == attempt:
            self._active.pop((run_id, task_id), None)

    def accept(self, token: AttemptToken) -> None:
        if (token.run_id, token.task_id, token.attempt) in self._cancelled:
            raise StaleAttemptError(
                "Result from a cancelled or timed-out attempt cannot be accepted",
                details={
                    "run_id": token.run_id,
                    "task_id": token.task_id,
                    "attempt": token.attempt,
                },
            )
        current = self._active.get((token.run_id, token.task_id))
        if current is None or current.generation != token.generation:
            raise StaleAttemptError(
                "Result from a stale attempt cannot be accepted",
                details={
                    "run_id": token.run_id,
                    "task_id": token.task_id,
                    "attempt": token.attempt,
                },
            )

    def is_active(self, token: AttemptToken) -> bool:
        try:
            self.accept(token)
        except StaleAttemptError:
            return False
        return True


class ActionRecord(StrictModel):
    """Content-minimized audit result for one executed/duplicate action."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    action_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    status: Literal["executed", "duplicate"]
    output_hash: str = Field(min_length=1)
    content_id: str = Field(min_length=1)


ActionHandler = Callable[[ActionRequest, TaskContract], Any]
Authorizer = Callable[[ActionRequest, TaskContract], Literal["allow", "deny", "hold"]]
ActionFaultHook = Callable[[], Awaitable[None]]


def compute_action_idempotency_key(
    *,
    run_id: str,
    task: TaskContract,
    action: ActionRequest,
    action_index: int,
) -> str:
    params_hash = canonical_hash(action.parameters)
    return action.idempotency_key or canonical_hash(
        {
            "run_id": run_id,
            "task_id": task.task_id,
            "step_id": task.step_id,
            "attempt": task.attempt,
            "action_id": action.action_id,
            "action_index": action_index,
            "params_hash": params_hash,
        }
    )


class ActionBroker:
    """Brokered action execution with allow-listing, idempotency, and audit."""

    def __init__(
        self,
        *,
        allowed_actions: Sequence[str],
        handlers: Mapping[str, ActionHandler] | None = None,
        authorizer: Authorizer | None = None,
    ) -> None:
        self.allowed_actions = frozenset(allowed_actions)
        self.handlers = dict(handlers or {})
        self.authorizer = authorizer
        self._lock = asyncio.Lock()

    async def _append(
        self,
        journal: JournalPort,
        *,
        run_id: str,
        event_type: JournalEventType,
        task: TaskContract,
        action: ActionRequest,
        idempotency_key: str,
        params_hash: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        merged: dict[str, Any] = {
            "action_id": action.action_id,
            "idempotency_key": idempotency_key,
            "params_hash": params_hash,
        }
        if details:
            merged.update(details)
        await journal.append(
            JournalEventDraft(
                run_id=run_id,
                event_type=event_type,
                actor="action_broker",
                task_id=task.task_id,
                step_id=task.step_id,
                attempt=task.attempt,
                payload_hash=params_hash,
                details=merged,
            )
        )

    async def _existing_execution(
        self,
        *,
        journal: JournalPort,
        run_id: str,
        idempotency_key: str,
    ) -> ActionRecord | None:
        events = await journal.events(run_id)
        for event in reversed(events):
            if (
                event.event_type == JournalEventType.ACTION_EXECUTED
                and event.details.get("idempotency_key") == idempotency_key
            ):
                content_id = event.details.get("content_id")
                output_hash = event.details.get("output_hash")
                if not isinstance(content_id, str) or not isinstance(output_hash, str):
                    raise ActionError("Recorded action event is missing content metadata")
                task_id = event.details.get("task_id", event.task_id or "unknown")
                attempt = event.details.get("attempt", event.attempt or 1)
                action_id = event.details.get("action_id", "unknown")
                return ActionRecord(
                    action_id=str(action_id),
                    idempotency_key=idempotency_key,
                    task_id=str(task_id),
                    attempt=int(attempt),
                    status="duplicate",
                    output_hash=output_hash,
                    content_id=content_id,
                )
        return None

    async def _record_failure(
        self,
        *,
        journal: JournalPort,
        run_id: str,
        task: TaskContract,
        descriptor: CapabilityDescriptor,
        action: ActionRequest,
        idempotency_key: str,
        params_hash: str,
        exc: Exception,
    ) -> NoReturn:
        if descriptor.side_effect_class == "external_non_idempotent":
            await self._append(
                journal,
                run_id=run_id,
                event_type=JournalEventType.ACTION_HELD,
                task=task,
                action=action,
                idempotency_key=idempotency_key,
                params_hash=params_hash,
                details={
                    "reason": "non_idempotent_unknown_outcome",
                    "error_type": type(exc).__name__,
                },
            )
            raise ActionHeldError(
                "Non-idempotent action outcome is unknown; reconciliation required",
                details={
                    "action_id": action.action_id,
                    "idempotency_key": idempotency_key,
                },
            ) from exc
        await self._append(
            journal,
            run_id=run_id,
            event_type=JournalEventType.ACTION_HELD,
            task=task,
            action=action,
            idempotency_key=idempotency_key,
            params_hash=params_hash,
            details={"reason": "action_failed", "error_type": type(exc).__name__},
        )
        raise ActionError(
            "Idempotent action execution failed",
            details={"action_id": action.action_id},
        ) from exc

    async def execute(
        self,
        *,
        run_id: str,
        task: TaskContract,
        descriptor: CapabilityDescriptor,
        action: ActionRequest,
        action_index: int,
        journal: JournalPort,
        content_store: ContentStore,
        action_fault_hook: ActionFaultHook | None = None,
        replay_mode: bool = False,
        replay_payload: dict[str, Any] | None = None,
    ) -> ActionRecord:
        params_hash = canonical_hash(action.parameters)
        idempotency_key = compute_action_idempotency_key(
            run_id=run_id, task=task, action=action, action_index=action_index
        )
        async with self._lock:
            existing = await self._existing_execution(
                journal=journal,
                run_id=run_id,
                idempotency_key=idempotency_key,
            )
            if existing is not None:
                return existing

            prior_events = await journal.events(run_id)
            prior_request = any(
                event.event_type == JournalEventType.ACTION_REQUESTED
                and event.details.get("idempotency_key") == idempotency_key
                for event in prior_events
            )
            if prior_request and descriptor.side_effect_class == "external_non_idempotent":
                await self._append(
                    journal,
                    run_id=run_id,
                    event_type=JournalEventType.ACTION_HELD,
                    task=task,
                    action=action,
                    idempotency_key=idempotency_key,
                    params_hash=params_hash,
                    details={"reason": "non_idempotent_unknown_outcome"},
                )
                raise ActionHeldError(
                    "Non-idempotent action has an unknown prior outcome; reconciliation required",
                    details={
                        "action_id": action.action_id,
                        "idempotency_key": idempotency_key,
                    },
                )

            await self._append(
                journal,
                run_id=run_id,
                event_type=JournalEventType.ACTION_REQUESTED,
                task=task,
                action=action,
                idempotency_key=idempotency_key,
                params_hash=params_hash,
                details={"action_index": action_index},
            )

            allowed = (
                action.action_id in self.allowed_actions
                and task.permitted_scope.allows_action(action.action_id)
            )
            decision = "allow" if allowed else "deny"
            if allowed and self.authorizer is not None:
                decision = self.authorizer(action, task)
            if decision == "hold":
                await self._append(
                    journal,
                    run_id=run_id,
                    event_type=JournalEventType.ACTION_HELD,
                    task=task,
                    action=action,
                    idempotency_key=idempotency_key,
                    params_hash=params_hash,
                    details={"reason": "policy_hold"},
                )
                raise ActionHeldError(
                    f"Action {action.action_id!r} was held by policy",
                    details={"action_id": action.action_id},
                )
            if decision != "allow":
                await self._append(
                    journal,
                    run_id=run_id,
                    event_type=JournalEventType.ACTION_DENIED,
                    task=task,
                    action=action,
                    idempotency_key=idempotency_key,
                    params_hash=params_hash,
                    details={"reason": "not_allowlisted"},
                )
                raise ActionDeniedError(
                    f"Action {action.action_id!r} is not authorized",
                    details={"action_id": action.action_id},
                )

            await self._append(
                journal,
                run_id=run_id,
                event_type=JournalEventType.ACTION_AUTHORIZED,
                task=task,
                action=action,
                idempotency_key=idempotency_key,
                params_hash=params_hash,
            )
            handler = self.handlers.get(action.action_id)
            if action_fault_hook is not None:
                try:
                    await action_fault_hook()
                except ExecutionCancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - contain injected fault hook
                    await self._record_failure(
                        journal=journal,
                        run_id=run_id,
                        task=task,
                        descriptor=descriptor,
                        action=action,
                        idempotency_key=idempotency_key,
                        params_hash=params_hash,
                        exc=exc,
                    )
            if replay_payload is not None:
                if replay_payload.get("action_id") != action.action_id:
                    raise ReplayMismatchError(
                        "Recorded action payload does not match requested action",
                        details={"action_id": action.action_id},
                    )
                content_id = await content_store.put(replay_payload)
                payload = replay_payload.get("output", {})
                output_hash = canonical_hash(payload)
            elif replay_mode:
                raise ReplayMismatchError(
                    "Control replay reached an action with no recorded output",
                    details={
                        "action_id": action.action_id,
                        "idempotency_key": idempotency_key,
                    },
                )
            else:
                if handler is None:
                    await self._append(
                        journal,
                        run_id=run_id,
                        event_type=JournalEventType.ACTION_DENIED,
                        task=task,
                        action=action,
                        idempotency_key=idempotency_key,
                        params_hash=params_hash,
                        details={"reason": "handler_missing"},
                    )
                    raise ActionDeniedError(
                        f"No broker handler registered for action {action.action_id!r}",
                        details={"action_id": action.action_id},
                    )
                try:
                    outcome = handler(action, task)
                    if inspect.isawaitable(outcome):
                        outcome = await outcome
                except ExecutionCancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - contain action handler failure
                    await self._record_failure(
                        journal=journal,
                        run_id=run_id,
                        task=task,
                        descriptor=descriptor,
                        action=action,
                        idempotency_key=idempotency_key,
                        params_hash=params_hash,
                        exc=exc,
                    )
                payload = outcome if isinstance(outcome, dict) else {"result": outcome}
                content_id = await content_store.put(
                    {"action_id": action.action_id, "output": payload}
                )
                output_hash = canonical_hash(payload)

            await self._append(
                journal,
                run_id=run_id,
                event_type=JournalEventType.ACTION_EXECUTED,
                task=task,
                action=action,
                idempotency_key=idempotency_key,
                params_hash=params_hash,
                details={
                    "task_id": task.task_id,
                    "attempt": task.attempt,
                    "content_id": content_id,
                    "output_hash": output_hash,
                },
            )
            return ActionRecord(
                action_id=action.action_id,
                idempotency_key=idempotency_key,
                task_id=task.task_id,
                attempt=task.attempt,
                status="executed",
                output_hash=output_hash,
                content_id=content_id,
            )


__all__ = [
    "ActionBroker",
    "ActionFaultHook",
    "ActionHandler",
    "ActionRecord",
    "AttemptGuard",
    "AttemptToken",
    "ExecutionBackend",
    "LocalAsyncExecutionBackend",
    "compute_action_idempotency_key",
]
