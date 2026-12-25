"""Centralized deterministic coordination manager for P1 protocols."""
from __future__ import annotations

import asyncio
import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from amxfl.coordination.contracts import (
    AgentResult,
    Budget,
    FailureInfo,
    HandoffRecord,
    RunStatus,
    TaskContract,
    TaskStatus,
)
from amxfl.coordination.descriptors import PermittedScope
from amxfl.coordination.discovery import CapabilityRegistry
from amxfl.coordination.errors import (
    ConditionEvaluationError,
    ContractValidationError,
    CoordinationError,
    InputBindingError,
    InvalidWorkflowError,
)
from amxfl.coordination.protocols import (
    ConflictPolicy,
    ConflictRecord,
    OutputCondition,
    ReviewVerdict,
    StepSpec,
    evaluate_condition,
)
from amxfl.coordination.traces import (
    CoordinationRunResult,
    TraceEventType,
    TraceRecorder,
)
from amxfl.coordination.validation import (
    ContractCatalog,
    EnvelopeDeduplicator,
    HandoffValidator,
)
from amxfl.core.contracts import new_id
from amxfl.observability.tracing import canonical_hash
from amxfl.state.views import ScopedContextBuilder


@dataclass(frozen=True)
class _StepOutcome:
    status: RunStatus
    result: AgentResult | None
    handoff: HandoffRecord
    failure: FailureInfo | None

    @property
    def ok(self) -> bool:
        return self.status == "completed"


_STATUS_MAP: dict[TaskStatus, RunStatus] = {
    "ok": "completed",
    "failed": "failed",
    "timeout": "failed",
    "cancelled": "cancelled",
    "rejected": "rejected",
}


class CoordinationManager:
    """Executes declared workflows through capability contracts and validated handoffs.

    This P1 implementation is deliberately centralized: one manager owns protocol
    transitions, selects agents through the capability registry, validates every handoff,
    and returns a complete trace/result. It performs no model calls and is provider-free.
    """

    def __init__(
        self,
        *,
        registry: CapabilityRegistry,
        contracts: ContractCatalog,
        context_builder: ScopedContextBuilder | None = None,
    ) -> None:
        self.registry = registry
        self.contracts = contracts
        self.validator = HandoffValidator(contracts)
        self.context_builder = context_builder or ScopedContextBuilder()
        self.envelopes = EnvelopeDeduplicator()

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _ensure_unique_steps(
        steps: Sequence[StepSpec], *, label: str = "steps"
    ) -> tuple[StepSpec, ...]:
        items = tuple(steps)
        if not items:
            raise InvalidWorkflowError(f"{label} must contain at least one step")
        ids = [step.step_id for step in items]
        duplicates = sorted({step_id for step_id in ids if ids.count(step_id) > 1})
        if duplicates:
            raise InvalidWorkflowError(
                f"{label} contain duplicate step ids: {', '.join(duplicates)}",
                details={"duplicate_step_ids": duplicates},
            )
        return items

    @staticmethod
    def _resolve_input(
        step: StepSpec,
        outputs: Mapping[str, dict[str, Any]],
    ) -> dict[str, Any]:
        resolved = copy.deepcopy(step.structured_input)
        for key, ref in step.input_refs.items():
            if ref.step_id not in outputs:
                raise InputBindingError(
                    f"Input binding for {key!r} references unavailable step {ref.step_id!r}"
                )
            source = outputs[ref.step_id]
            if ref.field is None:
                value = source
            else:
                if ref.field not in source:
                    raise InputBindingError(
                        f"Input binding for {key!r} references missing field "
                        f"{ref.field!r} on step {ref.step_id!r}"
                    )
                value = source[ref.field]
            resolved[key] = copy.deepcopy(value)
        return resolved

    def _make_handoff(
        self,
        *,
        task: TaskContract,
        step: StepSpec,
        agent_id: str | None,
        contract_validated: bool,
        result_validated: bool,
        reason: str | None,
        input_hash: str | None,
        output_hash: str | None = None,
        result_status: TaskStatus | None = None,
    ) -> HandoffRecord:
        return HandoffRecord(
            run_id=task.workflow_run_id,
            task_id=task.task_id,
            step_id=step.step_id,
            capability=step.capability,
            capability_version=step.capability_version,
            agent_id=agent_id,
            attempt=task.attempt,
            contract_validated=contract_validated,
            result_validated=result_validated,
            reason=reason,
            input_hash=input_hash,
            output_hash=output_hash,
            result_status=result_status,
        )

    async def _reject(
        self,
        *,
        recorder: TraceRecorder,
        task: TaskContract,
        step: StepSpec,
        agent_id: str | None,
        reason: str,
        code: str,
        input_hash: str | None,
        event_type: TraceEventType = TraceEventType.HANDOFF_REJECTED,
        contract_validated: bool = False,
        result_validated: bool = False,
        result_status: TaskStatus | None = None,
    ) -> _StepOutcome:
        handoff = self._make_handoff(
            task=task,
            step=step,
            agent_id=agent_id,
            contract_validated=contract_validated,
            result_validated=result_validated,
            reason=reason,
            input_hash=input_hash,
            result_status=result_status,
        )
        await recorder.record(
            event_type,
            step_id=step.step_id,
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=agent_id,
            input_hash=input_hash,
            detail=reason,
        )
        return _StepOutcome(
            status="failed",
            result=None,
            handoff=handoff,
            failure=FailureInfo(code=code, message=reason),
        )

    async def _dispatch_step(
        self,
        *,
        run_id: str,
        trace_id: str,
        recorder: TraceRecorder,
        step: StepSpec,
        input_data: dict[str, Any],
        workflow_budget: Budget,
        workflow_scope: PermittedScope,
        context_values: Mapping[str, Mapping[str, Any]] | None,
        parent_task_id: str | None = None,
    ) -> _StepOutcome:
        task = TaskContract(
            workflow_run_id=run_id,
            step_id=step.step_id,
            parent_task_id=parent_task_id,
            capability=step.capability,
            capability_version=step.capability_version,
            input_contract=step.input_contract,
            output_contract=step.output_contract,
            structured_input=input_data,
            budget=step.budget,
            permitted_scope=step.permitted_scope,
            trace_id=trace_id,
        )
        input_hash = canonical_hash(input_data)

        try:
            self.validator.validate_scope_narrowing(
                step.permitted_scope, workflow_scope
            )
            self.validator.validate_budget_within(step.budget, workflow_budget)
        except ContractValidationError as exc:
            return await self._reject(
                recorder=recorder,
                task=task,
                step=step,
                agent_id=None,
                reason=str(exc),
                code=exc.code,
                input_hash=input_hash,
            )

        try:
            registered = self.registry.resolve(
                capability_id=step.capability,
                capability_version=step.capability_version,
                input_contract=step.input_contract,
                output_contract=step.output_contract,
                explicit_agent_id=step.explicit_agent_id,
            )
        except CoordinationError as exc:
            return await self._reject(
                recorder=recorder,
                task=task,
                step=step,
                agent_id=None,
                reason=str(exc),
                code=exc.code,
                input_hash=input_hash,
            )

        agent_id = registered.agent.agent_id
        try:
            normalized_input = self.validator.validate_task(task, registered.descriptor)
        except ContractValidationError as exc:
            return await self._reject(
                recorder=recorder,
                task=task,
                step=step,
                agent_id=agent_id,
                reason=str(exc),
                code=exc.code,
                input_hash=input_hash,
            )

        task = task.model_copy(update={"structured_input": normalized_input})
        input_hash = canonical_hash(normalized_input)
        context = self.context_builder.build(
            run_id=run_id,
            task=task,
            available=context_values,
        )
        await recorder.record(
            TraceEventType.HANDOFF_VALIDATED,
            step_id=step.step_id,
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=agent_id,
            input_hash=input_hash,
            detail=f"capability={step.capability}@{step.capability_version}",
        )

        try:
            raw_result = await registered.agent.execute(task, context)
        except Exception as exc:  # noqa: BLE001 - agent faults must fail closed
            reason = f"Agent execution raised {type(exc).__name__}"
            handoff = self._make_handoff(
                task=task,
                step=step,
                agent_id=agent_id,
                contract_validated=True,
                result_validated=False,
                reason=reason,
                input_hash=input_hash,
            )
            await recorder.record(
                TraceEventType.AGENT_FAILED,
                step_id=step.step_id,
                task_id=task.task_id,
                attempt=task.attempt,
                agent_id=agent_id,
                input_hash=input_hash,
                detail=reason,
            )
            return _StepOutcome(
                status="failed",
                result=None,
                handoff=handoff,
                failure=FailureInfo(code="agent_exception", message=reason),
            )

        if not isinstance(raw_result, AgentResult):
            reason = "Agent returned a non-AgentResult envelope"
            return await self._reject(
                recorder=recorder,
                task=task,
                step=step,
                agent_id=agent_id,
                reason=reason,
                code="contract_validation_error",
                input_hash=input_hash,
                event_type=TraceEventType.RESULT_REJECTED,
                contract_validated=True,
                result_validated=False,
            )

        envelope_class = self.envelopes.classify(
            run_id=run_id,
            task_id=task.task_id,
            attempt=task.attempt,
            result=raw_result,
        )
        if envelope_class != "accepted":
            code = (
                "duplicate_result"
                if envelope_class == "duplicate"
                else "conflicting_duplicate_result"
            )
            reason = f"Result envelope classified as {envelope_class} and suppressed"
            return await self._reject(
                recorder=recorder,
                task=task,
                step=step,
                agent_id=agent_id,
                reason=reason,
                code=code,
                input_hash=input_hash,
                event_type=TraceEventType.RESULT_REJECTED,
                contract_validated=True,
                result_validated=False,
                result_status=raw_result.status,
            )

        try:
            result = self.validator.validate_result(
                task,
                agent_id=agent_id,
                descriptor=registered.descriptor,
                result=raw_result,
            )
        except ContractValidationError as exc:
            return await self._reject(
                recorder=recorder,
                task=task,
                step=step,
                agent_id=agent_id,
                reason=str(exc),
                code=exc.code,
                input_hash=input_hash,
                event_type=TraceEventType.RESULT_REJECTED,
                contract_validated=True,
                result_validated=False,
                result_status=raw_result.status,
            )

        output_hash = canonical_hash(result.output) if result.status == "ok" else None
        handoff = self._make_handoff(
            task=task,
            step=step,
            agent_id=agent_id,
            contract_validated=True,
            result_validated=True,
            reason=None,
            input_hash=input_hash,
            output_hash=output_hash,
            result_status=result.status,
        )
        if result.status != "ok":
            error = result.error or FailureInfo(
                code="agent_error", message="Agent returned a failure without details"
            )
            await recorder.record(
                TraceEventType.STEP_FAILED,
                step_id=step.step_id,
                task_id=task.task_id,
                attempt=task.attempt,
                agent_id=agent_id,
                input_hash=input_hash,
                detail=f"status={result.status}; code={error.code}",
            )
            return _StepOutcome(
                status=_STATUS_MAP[result.status],
                result=result,
                handoff=handoff,
                failure=error,
            )

        await recorder.record(
            TraceEventType.STEP_COMPLETED,
            step_id=step.step_id,
            task_id=task.task_id,
            attempt=task.attempt,
            agent_id=agent_id,
            input_hash=input_hash,
            output_hash=output_hash,
            detail=f"capability={step.capability}",
        )
        return _StepOutcome(
            status="completed",
            result=result,
            handoff=handoff,
            failure=None,
        )

    async def _finish_run(
        self,
        *,
        recorder: TraceRecorder,
        status: RunStatus,
        output: dict[str, Any] | None = None,
        failure: FailureInfo | None = None,
        task_results: Sequence[AgentResult] = (),
        handoffs: Sequence[HandoffRecord] = (),
        conflicts: Sequence[ConflictRecord] = (),
    ) -> CoordinationRunResult:
        event_type = (
            TraceEventType.RUN_COMPLETED
            if status == "completed"
            else TraceEventType.RUN_FAILED
        )
        detail = f"status={status}"
        if failure is not None:
            detail += f"; code={failure.code}"
        await recorder.record(event_type, detail=detail)
        trace = recorder.snapshot(status=status)
        return CoordinationRunResult(
            run_id=recorder.run_id,
            trace_id=recorder.trace_id,
            protocol=recorder.protocol,
            status=status,
            output=copy.deepcopy(output),
            failure=failure,
            task_results=tuple(task_results),
            handoffs=tuple(handoffs),
            conflicts=tuple(conflicts),
            trace=trace,
        )

    async def _resolve_conflicts(
        self,
        *,
        recorder: TraceRecorder,
        policy: ConflictPolicy,
        outputs: Mapping[str, dict[str, Any]],
    ) -> ConflictRecord | None:
        """Evaluate declared conflict policy over branch outputs, failing closed."""
        branch_hashes = {
            step_id: canonical_hash(output) for step_id, output in sorted(outputs.items())
        }
        observed_values: dict[str, Any] = {}
        for step_id, output in sorted(outputs.items()):
            if policy.decision_field not in output:
                raise ConditionEvaluationError(
                    f"Conflict decision field {policy.decision_field!r} is missing "
                    f"from step {step_id!r}",
                    details={"step_id": step_id, "field": policy.decision_field},
                )
            observed_values[step_id] = output[policy.decision_field]
        value_hashes = {
            step_id: canonical_hash(value) for step_id, value in observed_values.items()
        }
        if len(set(value_hashes.values())) <= 1:
            return None

        selected: str | None = None
        reason = ""
        if policy.kind == "priority":
            for candidate in policy.priority_step_ids:
                if candidate in outputs:
                    selected = candidate
                    reason = f"priority selected {candidate}"
                    break
            if selected is None:
                reason = "no declared priority branch matched"
        elif policy.kind == "quorum":
            groups: dict[str, list[str]] = {}
            for step_id, digest in sorted(value_hashes.items()):
                groups.setdefault(digest, []).append(step_id)
            assert policy.quorum is not None
            qualifying = [
                step_ids for step_ids in groups.values() if len(step_ids) >= policy.quorum
            ]
            if len(qualifying) == 1:
                selected = min(qualifying[0])
                reason = f"quorum of {policy.quorum} reached by {selected}"
            elif not qualifying:
                reason = f"no value reached quorum {policy.quorum}"
            else:
                reason = f"multiple values reached quorum {policy.quorum}"
        else:
            reason = "unanimous policy cannot resolve differing values"

        record = ConflictRecord(
            run_id=recorder.run_id,
            policy_id=policy.policy_id,
            policy_version=policy.policy_version,
            kind=policy.kind,
            decision_field=policy.decision_field,
            branch_output_hashes=branch_hashes,
            observed_value_hashes=value_hashes,
            resolved=selected is not None,
            selected_step_id=selected,
            reason=reason,
        )
        event_type = (
            TraceEventType.CONFLICT_RESOLVED
            if record.resolved
            else TraceEventType.CONFLICT_UNRESOLVED
        )
        await recorder.record(
            event_type,
            step_id=selected,
            detail=(
                f"policy={policy.policy_id}@{policy.policy_version}; "
                f"kind={policy.kind}; reason={reason}"
            ),
        )
        return record

    # ---------------------------------------------------------------- protocols

    async def run_sequential(
        self,
        *,
        steps: Sequence[StepSpec],
        budget: Budget,
        permitted_scope: PermittedScope,
        context_values: Mapping[str, Mapping[str, Any]] | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
    ) -> CoordinationRunResult:
        """Execute steps in declared order, binding prior outputs through input_refs."""
        ordered = self._ensure_unique_steps(steps)
        recorder = TraceRecorder(
            trace_id=trace_id or new_id("trace"),
            run_id=run_id or new_id("run"),
            protocol="sequential",
        )
        await recorder.record(TraceEventType.RUN_STARTED, detail=f"steps={len(ordered)}")

        results: list[AgentResult] = []
        handoffs: list[HandoffRecord] = []
        outputs: dict[str, dict[str, Any]] = {}

        for step in ordered:
            try:
                input_data = self._resolve_input(step, outputs)
            except InputBindingError as exc:
                return await self._finish_run(
                    recorder=recorder,
                    status="failed",
                    failure=FailureInfo(code=exc.code, message=str(exc)),
                    task_results=results,
                    handoffs=handoffs,
                )
            outcome = await self._dispatch_step(
                run_id=recorder.run_id,
                trace_id=recorder.trace_id,
                recorder=recorder,
                step=step,
                input_data=input_data,
                workflow_budget=budget,
                workflow_scope=permitted_scope,
                context_values=context_values,
            )
            handoffs.append(outcome.handoff)
            if outcome.result is not None:
                results.append(outcome.result)
            if not outcome.ok:
                return await self._finish_run(
                    recorder=recorder,
                    status=outcome.status,
                    failure=outcome.failure,
                    task_results=results,
                    handoffs=handoffs,
                )
            assert outcome.result is not None
            outputs[step.step_id] = outcome.result.output

        final_output = outputs[ordered[-1].step_id]
        return await self._finish_run(
            recorder=recorder,
            status="completed",
            output=final_output,
            task_results=results,
            handoffs=handoffs,
        )

    async def run_parallel(
        self,
        *,
        steps: Sequence[StepSpec],
        budget: Budget,
        permitted_scope: PermittedScope,
        aggregator: StepSpec | None = None,
        conflict_policy: ConflictPolicy | None = None,
        context_values: Mapping[str, Mapping[str, Any]] | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
    ) -> CoordinationRunResult:
        """Run independent branches concurrently and optionally aggregate/resolve conflicts."""
        branches = self._ensure_unique_steps(steps, label="parallel steps")
        if aggregator is not None and aggregator.step_id in {
            step.step_id for step in branches
        }:
            raise InvalidWorkflowError(
                "Aggregator step_id must be distinct from branch step ids",
                details={"step_id": aggregator.step_id},
            )

        recorder = TraceRecorder(
            trace_id=trace_id or new_id("trace"),
            run_id=run_id or new_id("run"),
            protocol="parallel",
        )
        await recorder.record(
            TraceEventType.RUN_STARTED,
            detail=f"branches={len(branches)}; aggregator={bool(aggregator)}",
        )
        try:
            branch_inputs = [self._resolve_input(step, {}) for step in branches]
        except InputBindingError as exc:
            return await self._finish_run(
                recorder=recorder,
                status="failed",
                failure=FailureInfo(code=exc.code, message=str(exc)),
            )

        outcomes = await asyncio.gather(
            *(
                self._dispatch_step(
                    run_id=recorder.run_id,
                    trace_id=recorder.trace_id,
                    recorder=recorder,
                    step=step,
                    input_data=input_data,
                    workflow_budget=budget,
                    workflow_scope=permitted_scope,
                    context_values=context_values,
                )
                for step, input_data in zip(branches, branch_inputs, strict=True)
            )
        )

        results: list[AgentResult] = []
        handoffs: list[HandoffRecord] = []
        outputs: dict[str, dict[str, Any]] = {}
        for step, outcome in zip(branches, outcomes, strict=True):
            handoffs.append(outcome.handoff)
            if outcome.result is not None:
                results.append(outcome.result)
            if outcome.ok:
                assert outcome.result is not None
                outputs[step.step_id] = outcome.result.output

        failed = next((outcome for outcome in outcomes if not outcome.ok), None)
        if failed is not None:
            return await self._finish_run(
                recorder=recorder,
                status=failed.status,
                failure=failed.failure,
                task_results=results,
                handoffs=handoffs,
            )

        conflicts: list[ConflictRecord] = []
        selected_conflict_output: dict[str, Any] | None = None
        if conflict_policy is not None:
            try:
                conflict_record = await self._resolve_conflicts(
                    recorder=recorder, policy=conflict_policy, outputs=outputs
                )
            except ConditionEvaluationError as exc:
                return await self._finish_run(
                    recorder=recorder,
                    status="failed",
                    failure=FailureInfo(code=exc.code, message=str(exc)),
                    task_results=results,
                    handoffs=handoffs,
                )
            if conflict_record is not None:
                conflicts.append(conflict_record)
                if not conflict_record.resolved:
                    return await self._finish_run(
                        recorder=recorder,
                        status="held",
                        failure=FailureInfo(
                            code="conflict_unresolved",
                            message=conflict_record.reason,
                        ),
                        task_results=results,
                        handoffs=handoffs,
                        conflicts=conflicts,
                    )
                assert conflict_record.selected_step_id is not None
                selected_conflict_output = outputs[conflict_record.selected_step_id]

        if aggregator is None:
            return await self._finish_run(
                recorder=recorder,
                status="completed",
                output=(
                    selected_conflict_output
                    if selected_conflict_output is not None
                    else {"branches": outputs}
                ),
                task_results=results,
                handoffs=handoffs,
                conflicts=conflicts,
            )

        try:
            aggregate_input = self._resolve_input(aggregator, outputs)
        except InputBindingError as exc:
            return await self._finish_run(
                recorder=recorder,
                status="failed",
                failure=FailureInfo(code=exc.code, message=str(exc)),
                task_results=results,
                handoffs=handoffs,
                conflicts=conflicts,
            )
        aggregate_input["branches"] = copy.deepcopy(outputs)
        aggregate_input["selected_step_id"] = (
            conflicts[0].selected_step_id if conflicts else None
        )
        aggregate_outcome = await self._dispatch_step(
            run_id=recorder.run_id,
            trace_id=recorder.trace_id,
            recorder=recorder,
            step=aggregator,
            input_data=aggregate_input,
            workflow_budget=budget,
            workflow_scope=permitted_scope,
            context_values=context_values,
        )
        handoffs.append(aggregate_outcome.handoff)
        if aggregate_outcome.result is not None:
            results.append(aggregate_outcome.result)
        if not aggregate_outcome.ok:
            return await self._finish_run(
                recorder=recorder,
                status=aggregate_outcome.status,
                failure=aggregate_outcome.failure,
                task_results=results,
                handoffs=handoffs,
                conflicts=conflicts,
            )
        assert aggregate_outcome.result is not None
        return await self._finish_run(
            recorder=recorder,
            status="completed",
            output=aggregate_outcome.result.output,
            task_results=results,
            handoffs=handoffs,
            conflicts=conflicts,
        )

    async def run_conditional_escalation(
        self,
        *,
        primary: StepSpec,
        escalation: StepSpec,
        condition: OutputCondition,
        budget: Budget,
        permitted_scope: PermittedScope,
        context_values: Mapping[str, Mapping[str, Any]] | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
    ) -> CoordinationRunResult:
        """Run a primary step and escalate only when a declared condition matches."""
        self._ensure_unique_steps([primary, escalation], label="escalation steps")
        recorder = TraceRecorder(
            trace_id=trace_id or new_id("trace"),
            run_id=run_id or new_id("run"),
            protocol="conditional_escalation",
        )
        await recorder.record(
            TraceEventType.RUN_STARTED,
            detail=f"primary={primary.step_id}; escalation={escalation.step_id}",
        )
        results: list[AgentResult] = []
        handoffs: list[HandoffRecord] = []

        try:
            primary_input = self._resolve_input(primary, {})
        except InputBindingError as exc:
            return await self._finish_run(
                recorder=recorder,
                status="failed",
                failure=FailureInfo(code=exc.code, message=str(exc)),
            )
        primary_outcome = await self._dispatch_step(
            run_id=recorder.run_id,
            trace_id=recorder.trace_id,
            recorder=recorder,
            step=primary,
            input_data=primary_input,
            workflow_budget=budget,
            workflow_scope=permitted_scope,
            context_values=context_values,
        )
        handoffs.append(primary_outcome.handoff)
        if primary_outcome.result is not None:
            results.append(primary_outcome.result)
        if not primary_outcome.ok:
            return await self._finish_run(
                recorder=recorder,
                status=primary_outcome.status,
                failure=primary_outcome.failure,
                task_results=results,
                handoffs=handoffs,
            )
        assert primary_outcome.result is not None
        primary_output = primary_outcome.result.output

        try:
            triggered = evaluate_condition(condition, primary_output)
        except ConditionEvaluationError as exc:
            return await self._finish_run(
                recorder=recorder,
                status="failed",
                failure=FailureInfo(code=exc.code, message=str(exc)),
                task_results=results,
                handoffs=handoffs,
            )

        if not triggered:
            await recorder.record(
                TraceEventType.ESCALATION_SKIPPED,
                step_id=escalation.step_id,
                detail=f"condition={condition.field} {condition.operator}",
            )
            return await self._finish_run(
                recorder=recorder,
                status="completed",
                output=primary_output,
                task_results=results,
                handoffs=handoffs,
            )

        await recorder.record(
            TraceEventType.ESCALATION_TRIGGERED,
            step_id=escalation.step_id,
            detail=f"condition={condition.field} {condition.operator}",
        )
        try:
            escalation_input = self._resolve_input(
                escalation, {primary.step_id: primary_output}
            )
        except InputBindingError as exc:
            return await self._finish_run(
                recorder=recorder,
                status="failed",
                failure=FailureInfo(code=exc.code, message=str(exc)),
                task_results=results,
                handoffs=handoffs,
            )
        escalation_outcome = await self._dispatch_step(
            run_id=recorder.run_id,
            trace_id=recorder.trace_id,
            recorder=recorder,
            step=escalation,
            input_data=escalation_input,
            workflow_budget=budget,
            workflow_scope=permitted_scope,
            context_values=context_values,
            parent_task_id=primary_outcome.handoff.task_id,
        )
        handoffs.append(escalation_outcome.handoff)
        if escalation_outcome.result is not None:
            results.append(escalation_outcome.result)
        if not escalation_outcome.ok:
            return await self._finish_run(
                recorder=recorder,
                status=escalation_outcome.status,
                failure=escalation_outcome.failure,
                task_results=results,
                handoffs=handoffs,
            )
        assert escalation_outcome.result is not None
        return await self._finish_run(
            recorder=recorder,
            status="completed",
            output=escalation_outcome.result.output,
            task_results=results,
            handoffs=handoffs,
        )

    async def run_review_verification(
        self,
        *,
        producer: StepSpec,
        reviewer: StepSpec,
        budget: Budget,
        permitted_scope: PermittedScope,
        validator: StepSpec | None = None,
        max_cycles: int = 2,
        context_values: Mapping[str, Mapping[str, Any]] | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
    ) -> CoordinationRunResult:
        """Run producer -> reviewer (bounded revise cycles) -> optional validator.

        Reviewer output must satisfy ``{"verdict": "accept"|"revise"|"reject",
        "feedback": str}``. On revision cycles the coordinator adds
        ``previous_output`` and ``review_feedback`` to the producer's structured input;
        the producer's input contract must declare those optional fields when revision
        cycles are possible. Reviewer input receives ``producer_output`` and ``cycle``;
        optional validator input receives ``producer_output`` and ``review_verdict``.
        """
        if not isinstance(max_cycles, int) or not 1 <= max_cycles <= 5:
            raise InvalidWorkflowError(
                "max_cycles must be an integer between 1 and 5",
                details={"max_cycles": max_cycles},
            )
        specs = [producer, reviewer]
        if validator is not None:
            specs.append(validator)
        self._ensure_unique_steps(specs, label="review steps")

        recorder = TraceRecorder(
            trace_id=trace_id or new_id("trace"),
            run_id=run_id or new_id("run"),
            protocol="review_verification",
        )
        await recorder.record(
            TraceEventType.RUN_STARTED,
            detail=f"max_cycles={max_cycles}; validator={bool(validator)}",
        )
        results: list[AgentResult] = []
        handoffs: list[HandoffRecord] = []
        outputs: dict[str, dict[str, Any]] = {}
        previous_output: dict[str, Any] | None = None
        feedback = ""

        for cycle in range(max_cycles):
            try:
                producer_input = self._resolve_input(producer, outputs)
            except InputBindingError as exc:
                return await self._finish_run(
                    recorder=recorder,
                    status="failed",
                    failure=FailureInfo(code=exc.code, message=str(exc)),
                    task_results=results,
                    handoffs=handoffs,
                )
            if cycle > 0 and previous_output is not None:
                producer_input["previous_output"] = copy.deepcopy(previous_output)
                producer_input["review_feedback"] = feedback

            producer_outcome = await self._dispatch_step(
                run_id=recorder.run_id,
                trace_id=recorder.trace_id,
                recorder=recorder,
                step=producer,
                input_data=producer_input,
                workflow_budget=budget,
                workflow_scope=permitted_scope,
                context_values=context_values,
            )
            handoffs.append(producer_outcome.handoff)
            if producer_outcome.result is not None:
                results.append(producer_outcome.result)
            if not producer_outcome.ok:
                return await self._finish_run(
                    recorder=recorder,
                    status=producer_outcome.status,
                    failure=producer_outcome.failure,
                    task_results=results,
                    handoffs=handoffs,
                )
            assert producer_outcome.result is not None
            producer_output = producer_outcome.result.output
            outputs[producer.step_id] = producer_output

            try:
                reviewer_input = self._resolve_input(reviewer, outputs)
            except InputBindingError as exc:
                return await self._finish_run(
                    recorder=recorder,
                    status="failed",
                    failure=FailureInfo(code=exc.code, message=str(exc)),
                    task_results=results,
                    handoffs=handoffs,
                )
            reviewer_input["producer_output"] = copy.deepcopy(producer_output)
            reviewer_input["cycle"] = cycle

            reviewer_outcome = await self._dispatch_step(
                run_id=recorder.run_id,
                trace_id=recorder.trace_id,
                recorder=recorder,
                step=reviewer,
                input_data=reviewer_input,
                workflow_budget=budget,
                workflow_scope=permitted_scope,
                context_values=context_values,
                parent_task_id=producer_outcome.handoff.task_id,
            )
            handoffs.append(reviewer_outcome.handoff)
            if reviewer_outcome.result is not None:
                results.append(reviewer_outcome.result)
            if not reviewer_outcome.ok:
                return await self._finish_run(
                    recorder=recorder,
                    status=reviewer_outcome.status,
                    failure=reviewer_outcome.failure,
                    task_results=results,
                    handoffs=handoffs,
                )
            assert reviewer_outcome.result is not None
            reviewer_output = reviewer_outcome.result.output

            try:
                verdict = ReviewVerdict.model_validate(
                    {
                        key: reviewer_output[key]
                        for key in ("verdict", "feedback")
                        if key in reviewer_output
                    }
                )
            except ValidationError:
                return await self._finish_run(
                    recorder=recorder,
                    status="failed",
                    failure=FailureInfo(
                        code="review_verdict_invalid",
                        message="Reviewer output does not satisfy the review verdict contract",
                    ),
                    task_results=results,
                    handoffs=handoffs,
                )

            await recorder.record(
                TraceEventType.REVIEW_CYCLE,
                step_id=reviewer.step_id,
                task_id=reviewer_outcome.handoff.task_id,
                agent_id=reviewer_outcome.handoff.agent_id,
                detail=f"cycle={cycle}; verdict={verdict.verdict}",
            )

            if verdict.verdict == "reject":
                return await self._finish_run(
                    recorder=recorder,
                    status="rejected",
                    failure=FailureInfo(
                        code="review_rejected",
                        message=verdict.feedback or "Reviewer rejected the output",
                    ),
                    task_results=results,
                    handoffs=handoffs,
                )

            if verdict.verdict == "accept":
                if validator is None:
                    return await self._finish_run(
                        recorder=recorder,
                        status="completed",
                        output=producer_output,
                        task_results=results,
                        handoffs=handoffs,
                    )
                outputs[reviewer.step_id] = reviewer_output
                try:
                    validator_input = self._resolve_input(validator, outputs)
                except InputBindingError as exc:
                    return await self._finish_run(
                        recorder=recorder,
                        status="failed",
                        failure=FailureInfo(code=exc.code, message=str(exc)),
                        task_results=results,
                        handoffs=handoffs,
                    )
                validator_input["producer_output"] = copy.deepcopy(producer_output)
                validator_input["review_verdict"] = copy.deepcopy(reviewer_output)
                validator_outcome = await self._dispatch_step(
                    run_id=recorder.run_id,
                    trace_id=recorder.trace_id,
                    recorder=recorder,
                    step=validator,
                    input_data=validator_input,
                    workflow_budget=budget,
                    workflow_scope=permitted_scope,
                    context_values=context_values,
                    parent_task_id=reviewer_outcome.handoff.task_id,
                )
                handoffs.append(validator_outcome.handoff)
                if validator_outcome.result is not None:
                    results.append(validator_outcome.result)
                if not validator_outcome.ok:
                    return await self._finish_run(
                        recorder=recorder,
                        status=validator_outcome.status,
                        failure=validator_outcome.failure,
                        task_results=results,
                        handoffs=handoffs,
                    )
                assert validator_outcome.result is not None
                return await self._finish_run(
                    recorder=recorder,
                    status="completed",
                    output=validator_outcome.result.output,
                    task_results=results,
                    handoffs=handoffs,
                )

            if cycle == max_cycles - 1:
                return await self._finish_run(
                    recorder=recorder,
                    status="held",
                    failure=FailureInfo(
                        code="review_cycle_limit",
                        message=f"Review did not accept within {max_cycles} cycles",
                    ),
                    task_results=results,
                    handoffs=handoffs,
                )
            previous_output = producer_output
            feedback = verdict.feedback

        raise InvalidWorkflowError("Review loop exited without a terminal outcome")
