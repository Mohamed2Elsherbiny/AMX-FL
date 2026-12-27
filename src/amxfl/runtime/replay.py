"""Run manifests and deterministic control replay for v3 P2."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from amxfl.coordination.contracts import AgentResult
from amxfl.core.contracts import StrictModel
from amxfl.observability.tracing import canonical_hash
from amxfl.runtime.faults import FaultScheduleEntry
from amxfl.runtime.workflow import WorkflowSpec
from amxfl.state.models import StateEnvelope

if TYPE_CHECKING:
    from amxfl.coordination.discovery import CapabilityRegistry
    from amxfl.coordination.validation import ContractCatalog
    from amxfl.runtime.execution import ActionBroker
    from amxfl.runtime.supervisor import SupervisedRunResult

FRAMEWORK_VERSION = "3.0.0-p2"
SCHEMA_VERSIONS: dict[str, str] = {
    "state": "1.0.0",
    "journal": "1.0.0",
    "checkpoint": "1.0.0",
    "workflow": "1.0.0",
    "task": "1.0.0",
    "context": "1.0.0",
}

# Generated identifiers/timestamps are normalized out of replay fingerprints.
_NORMALIZED_DETAIL_KEYS = frozenset(
    {
        "checkpoint_id",
        "handoff_id",
        "view_id",
        "occurred_at",
        "updated_at",
        "event_id",
    }
)


class RecordedAgentOutcome(StrictModel):
    """Recorded dispatch outcome used by deterministic control replay."""

    step_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    kind: Literal["result", "exception", "timeout", "cancelled", "malformed"]
    result: AgentResult | None = None
    malformed_payload: Any = None
    error_type: str | None = None
    error_message: str | None = None


class RecordedActionOutput(StrictModel):
    """Governed action output recorded so replay never re-sends a side effect."""

    idempotency_key: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    content_id: str = Field(min_length=1)
    output_hash: str = Field(min_length=1)
    payload: dict[str, Any]


class RunManifest(StrictModel):
    """Complete version/config/fault/outcome manifest for a supervised run."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    framework_version: str = FRAMEWORK_VERSION
    schema_versions: dict[str, str] = Field(
        default_factory=lambda: dict(SCHEMA_VERSIONS)
    )
    workflow: WorkflowSpec
    workflow_hash: str = Field(min_length=1)
    policy_versions: dict[str, str] = Field(default_factory=dict)
    config_hash: str = Field(min_length=1)
    seed: int = 0
    clock_start_ms: int = 0
    fault_schedule: tuple[FaultScheduleEntry, ...] = ()
    initial_state_snapshots: tuple[StateEnvelope, ...] = ()
    recorded_outcomes: tuple[RecordedAgentOutcome, ...] = ()
    recorded_action_outputs: tuple[RecordedActionOutput, ...] = ()

    @classmethod
    def build(
        cls,
        *,
        run_id: str,
        trace_id: str,
        workflow: WorkflowSpec,
        fault_schedule: tuple[FaultScheduleEntry, ...],
        initial_state_snapshots: tuple[StateEnvelope, ...],
        recorded_outcomes: tuple[RecordedAgentOutcome, ...],
        recorded_action_outputs: tuple[RecordedActionOutput, ...] = (),
        clock_start_ms: int = 0,
    ) -> RunManifest:
        return cls(
            run_id=run_id,
            trace_id=trace_id,
            workflow=workflow,
            workflow_hash=canonical_hash(workflow.model_dump(mode="json")),
            policy_versions=dict(workflow.policy_versions),
            config_hash=canonical_hash(workflow.config),
            seed=workflow.seed,
            clock_start_ms=clock_start_ms,
            fault_schedule=fault_schedule,
            initial_state_snapshots=initial_state_snapshots,
            recorded_outcomes=recorded_outcomes,
            recorded_action_outputs=recorded_action_outputs,
        )


def _normalize_detail_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _normalize_detail_value(item)
            for key, item in sorted(value.items())
            if key not in _NORMALIZED_DETAIL_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_detail_value(item) for item in value]
    return value


def result_fingerprint(result: SupervisedRunResult) -> dict[str, Any]:
    """Normalized control-replay fingerprint (timestamps/random IDs excluded)."""
    lifecycle = [
        {
            "entity_type": event.entity_type,
            "entity_id": event.entity_id,
            "from_state": event.from_state,
            "to_state": event.to_state,
            "reason": event.reason,
            "attempt": event.attempt,
            "step_id": event.step_id,
            "task_id": event.task_id,
        }
        for event in result.lifecycle_events
    ]
    handoffs = [
        {
            "run_id": handoff.run_id,
            "task_id": handoff.task_id,
            "step_id": handoff.step_id,
            "capability": handoff.capability,
            "capability_version": handoff.capability_version,
            "agent_id": handoff.agent_id,
            "attempt": handoff.attempt,
            "contract_validated": handoff.contract_validated,
            "result_validated": handoff.result_validated,
            "reason": handoff.reason,
            "input_hash": handoff.input_hash,
            "output_hash": handoff.output_hash,
            "result_status": handoff.result_status,
        }
        for handoff in result.handoffs
    ]
    journal_events = []
    for event in result.journal_events:
        payload_hash: str | None = event.payload_hash
        if str(event.event_type) == "checkpoint_written":
            # Checkpoint digests embed recorded timestamps; exclude only that volatile hash.
            payload_hash = None
        journal_events.append(
            {
                "event_type": str(event.event_type),
                "actor": event.actor,
                "task_id": event.task_id,
                "step_id": event.step_id,
                "attempt": event.attempt,
                "scope": event.scope,
                "scope_id": event.scope_id,
                "revision": event.revision,
                "payload_hash": payload_hash,
                "details": _normalize_detail_value(event.details),
            }
        )
    state_revisions = [
        {
            "key": snapshot.key,
            "scope": snapshot.scope,
            "scope_id": snapshot.scope_id,
            "revision": snapshot.revision,
            "value_hash": canonical_hash(snapshot.value),
            "tombstone": snapshot.tombstone,
            "content_id": snapshot.content_id,
            "last_event_seq": snapshot.last_event_seq,
        }
        for snapshot in result.final_state
    ]
    return {
        "status": result.status,
        "output": result.output,
        "failure": result.failure.model_dump(mode="json") if result.failure else None,
        "lifecycle": lifecycle,
        "handoffs": handoffs,
        "journal": journal_events,
        "state_revisions": state_revisions,
    }


def fingerprints_match(
    original: SupervisedRunResult, replay: SupervisedRunResult
) -> tuple[bool, tuple[str, ...]]:
    a = result_fingerprint(original)
    b = result_fingerprint(replay)
    mismatches: list[str] = []
    for key in sorted(set(a) | set(b)):
        if a.get(key) != b.get(key):
            mismatches.append(key)
    return not mismatches, tuple(mismatches)


async def replay_run(
    manifest: RunManifest,
    *,
    registry: CapabilityRegistry,
    contracts: ContractCatalog,
    action_broker: ActionBroker | None = None,
    initial_state_snapshots: tuple[StateEnvelope, ...] | None = None,
) -> SupervisedRunResult:
    """Re-execute control transitions using recorded outcomes and fault schedule."""
    from amxfl.runtime.faults import DeterministicFaultInjector
    from amxfl.runtime.supervisor import RuntimeSupervisor

    faults = DeterministicFaultInjector(entries=manifest.fault_schedule)
    supervisor = RuntimeSupervisor.create(
        registry=registry,
        contracts=contracts,
        fault_injector=faults,
        action_broker=action_broker,
        recorded_outcomes={
            (item.task_id, item.attempt): item for item in manifest.recorded_outcomes
        },
        recorded_action_outputs={
            item.idempotency_key: item for item in manifest.recorded_action_outputs
        },
        replay_mode=True,
    )
    snapshots = (
        manifest.initial_state_snapshots
        if initial_state_snapshots is None
        else initial_state_snapshots
    )
    if snapshots:
        supervisor.restore_initial_snapshots(snapshots)
    return await supervisor.run(
        manifest.workflow,
        run_id=manifest.run_id,
        trace_id=manifest.trace_id,
    )


class ReplayReport(StrictModel):
    """Result of comparing an original run with deterministic control replay."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    matched: bool
    mismatches: tuple[str, ...] = ()
    replay_result: Any = None


async def replay_and_compare(
    original: SupervisedRunResult,
    manifest: RunManifest,
    *,
    registry: CapabilityRegistry,
    contracts: ContractCatalog,
    action_broker: ActionBroker | None = None,
) -> ReplayReport:
    replay_result = await replay_run(
        manifest,
        registry=registry,
        contracts=contracts,
        action_broker=action_broker,
    )
    matched, mismatches = fingerprints_match(original, replay_result)
    return ReplayReport(
        matched=matched,
        mismatches=mismatches,
        replay_result=replay_result,
    )


__all__ = [
    "FRAMEWORK_VERSION",
    "SCHEMA_VERSIONS",
    "RecordedActionOutput",
    "RecordedAgentOutcome",
    "ReplayReport",
    "RunManifest",
    "fingerprints_match",
    "replay_and_compare",
    "replay_run",
    "result_fingerprint",
]
