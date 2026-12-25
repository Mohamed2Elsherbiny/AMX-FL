"""Deterministic orchestration engine for the RAR intervention lifecycle."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field, ValidationError

from amxfl.agents.equity import EquityReport
from amxfl.agents.evaluator import PedagogicalEvaluation
from amxfl.core.agent import BaseAgent
from amxfl.core.context import AgentContext, TurnRequest, TurnResult
from amxfl.core.contracts import (
    AgentError,
    AgentRequest,
    AgentResponse,
    EvidenceItem,
    GeneratedResponse,
    InteractionTurn,
    StrictModel,
    new_id,
    utcnow,
)
from amxfl.core.errors import (
    AMXFLError,
    FailureCode,
    RoleResolutionError,
    StateNotFoundError,
)
from amxfl.core.events import Event, EventBus, EventType
from amxfl.core.registry import AgentRegistry
from amxfl.core.state import GroupState, LearnerState, SessionState
from amxfl.core.state_updates import (
    apply_group_participation_update,
    apply_learner_turn_update,
)
from amxfl.core.store import SessionStore
from amxfl.knowledge.models import RetrievalQuery, RetrievalResult
from amxfl.knowledge.retrieval import Retriever
from amxfl.observability.tracing import (
    DecisionTrace,
    InMemoryTraceSink,
    TraceBuilder,
    TraceSink,
    canonical_hash,
)
from amxfl.orchestration.execution import invoke_agent
from amxfl.orchestration.recovery import RecoveryPolicy
from amxfl.policies.engine import PolicyEngine
from amxfl.policies.interventions import (
    CatalogValidationError,
    InterventionDefinition,
    InterventionRegistry,
)
from amxfl.policies.models import PolicyContext, PolicyDecision, SituationAssessment
from amxfl.validation.models import ResponseValidationReport, ResponseValidationRequest
from amxfl.validation.validator import CompositeResponseValidator


class EngineConfig(StrictModel):
    """Versioned engine configuration captured in every decision trace."""

    engine_version: str = "0.2.0"
    moderator_role: str = "moderator"
    tutor_role: str = "tutor"
    moderator_agent_id: str | None = None
    tutor_agent_id: str | None = None
    equity_monitor_role: str | None = "equity_monitor"
    equity_monitor_agent_id: str | None = None
    evaluator_role: str | None = "pedagogical_evaluator"
    evaluator_agent_id: str | None = None
    retrieval_top_k: int = Field(default=5, ge=1, le=50)
    retrieval_min_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    retrieval_timeout_s: float = Field(default=10.0, gt=0.0, le=120.0)


@dataclass(frozen=True)
class _Selection:
    kind: Literal["allow", "no_intervention", "denied"]
    decision: PolicyDecision
    intervention: InterventionDefinition | None = None
    failure: AgentError | None = None


class OrchestrationEngine:
    """Runs one turn through assessment -> policy -> generation -> validation.

    All control flow, retries, fallback selection, state updates, and trace
    writes are deterministic Python. Agents never call one another and never
    mutate shared state.
    """

    def __init__(
        self,
        *,
        registry: AgentRegistry,
        policy_engine: PolicyEngine,
        validator: CompositeResponseValidator | None = None,
        store: SessionStore | None = None,
        event_bus: EventBus | None = None,
        trace_sink: TraceSink | None = None,
        recovery_policy: RecoveryPolicy | None = None,
        config: EngineConfig | None = None,
        retriever: Retriever | None = None,
    ) -> None:
        from amxfl.core.store import InMemorySessionStore

        self.registry = registry
        self.policy_engine = policy_engine
        self.interventions: InterventionRegistry = policy_engine.interventions
        self.validator = validator or CompositeResponseValidator()
        self.store = store or InMemorySessionStore()
        self.event_bus = event_bus or EventBus()
        self.trace_sink = trace_sink or InMemoryTraceSink()
        self.recovery_policy = recovery_policy or RecoveryPolicy()
        self.config = config or EngineConfig()
        self.retriever = retriever
        self._session_locks: dict[str, asyncio.Lock] = {}

    @property
    def config_hash(self) -> str:
        return canonical_hash(
            {
                "engine_version": self.config.engine_version,
                "policy_version": self.policy_engine.policy_version,
                "taxonomy_id": self.interventions.taxonomy_id,
                "taxonomy_version": self.interventions.taxonomy_version,
                "taxonomy_hash": self.interventions.config_hash,
                "moderator_role": self.config.moderator_role,
                "tutor_role": self.config.tutor_role,
                "moderator_agent_id": self.config.moderator_agent_id,
                "tutor_agent_id": self.config.tutor_agent_id,
                "equity_monitor_role": self.config.equity_monitor_role,
                "equity_monitor_agent_id": self.config.equity_monitor_agent_id,
                "evaluator_role": self.config.evaluator_role,
                "evaluator_agent_id": self.config.evaluator_agent_id,
                "retrieval_top_k": self.config.retrieval_top_k,
                "retrieval_min_relevance": self.config.retrieval_min_relevance,
                "retrieval_timeout_s": self.config.retrieval_timeout_s,
                "retriever_version": getattr(self.retriever, "version", None),
                "recovery_policy": self.recovery_policy.model_dump(mode="json"),
            }
        )

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        lock = self._session_locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[session_id] = lock
        return lock

    async def _publish(
        self,
        event_type: EventType,
        *,
        trace_id: str,
        session_id: str,
        source: str,
        payload: dict[str, object] | None = None,
    ) -> None:
        await self.event_bus.publish(
            Event(
                type=event_type,
                trace_id=trace_id,
                session_id=session_id,
                source=source,
                payload=dict(payload or {}),
            )
        )

    def _new_builder(self, *, trace_id: str, session_id: str, turn_id: str) -> TraceBuilder:
        return TraceBuilder(
            trace_id=trace_id,
            session_id=session_id,
            turn_id=turn_id,
            engine_version=self.config.engine_version,
            policy_version=self.policy_engine.policy_version,
            taxonomy_version=self.interventions.taxonomy_version,
            config_hash=self.config_hash,
        )

    async def _finish(
        self,
        builder: TraceBuilder,
        *,
        outcome_status: Literal["completed", "no_intervention", "held", "failed"],
        result: TurnResult,
        selected_intervention_id: str | None = None,
        validation_report_id: str | None = None,
    ) -> TurnResult:
        trace = builder.finish(
            outcome_status=outcome_status,
            selected_intervention_id=selected_intervention_id,
            validation_report_id=validation_report_id,
        )
        await self.trace_sink.write(trace)
        return result

    def _resolve_agent(
        self, *, role: str, configured_agent_id: str | None
    ) -> BaseAgent:
        if configured_agent_id is not None:
            agent = self.registry.get(configured_agent_id)
            if role not in agent.capabilities.roles:
                raise RoleResolutionError(
                    f"Agent {configured_agent_id!r} does not declare role {role!r}"
                )
            return agent
        matches = self.registry.find_by_role(role)
        if len(matches) != 1:
            ids = ", ".join(agent.agent_id for agent in matches)
            raise RoleResolutionError(
                f"Role {role!r} is ambiguous; configure an explicit agent id ({ids})"
            )
        return matches[0]

    def _resolve_optional_agent(
        self, *, role: str | None, configured_agent_id: str | None
    ) -> BaseAgent | None:
        """Resolve an optional auxiliary role; ambiguity or bad config errors."""
        if configured_agent_id is not None:
            agent = self.registry.get(configured_agent_id)
            if role is not None and role not in agent.capabilities.roles:
                raise RoleResolutionError(
                    f"Agent {configured_agent_id!r} does not declare role {role!r}"
                )
            return agent
        if role is None:
            return None
        try:
            matches = self.registry.find_by_role(role)
        except RoleResolutionError:
            return None
        if len(matches) > 1:
            ids = ", ".join(agent.agent_id for agent in matches)
            raise RoleResolutionError(
                f"Role {role!r} is ambiguous; configure an explicit agent id ({ids})"
            )
        return matches[0]

    async def _invoke_agent(
        self,
        *,
        builder: TraceBuilder,
        agent: BaseAgent,
        request: AgentRequest,
        context: AgentContext,
        step_name: str,
        attempt: int,
        event_session_id: str,
    ) -> AgentResponse:
        await self._publish(
            EventType.AGENT_INVOKED,
            trace_id=request.trace_id,
            session_id=event_session_id,
            source="orchestration",
            payload={"agent_id": agent.agent_id, "task": request.task, "attempt": attempt},
        )
        response = await invoke_agent(agent, request, context)
        builder.add_step(
            name=step_name,
            kind="agent",
            status="ok" if response.status == "ok" else "failed",
            attempt=attempt,
            agent_id=response.agent_id,
            agent_version=response.agent_version,
            provider=response.provider,
            model=response.model,
            input_hash=canonical_hash(
                {"task": request.task, "payload": request.payload, "attempt": attempt}
            ),
            output_hash=canonical_hash(response.output),
            error_code=response.error.code if response.error else None,
            usage=response.usage,
            detail=response.error.message if response.error else "agent response ok",
        )
        if response.status == "ok":
            await self._publish(
                EventType.AGENT_COMPLETED,
                trace_id=request.trace_id,
                session_id=event_session_id,
                source="orchestration",
                payload={"agent_id": agent.agent_id, "task": request.task, "attempt": attempt},
            )
        else:
            await self._publish(
                EventType.AGENT_FAILED,
                trace_id=request.trace_id,
                session_id=event_session_id,
                source="orchestration",
                payload={
                    "agent_id": agent.agent_id,
                    "task": request.task,
                    "attempt": attempt,
                    "error_code": response.error.code if response.error else None,
                },
            )
        return response

    async def _assess(
        self,
        *,
        builder: TraceBuilder,
        moderator: BaseAgent,
        turn_request: TurnRequest,
        turn_id: str,
        trace_id: str,
        context: AgentContext,
    ) -> tuple[SituationAssessment | None, AgentError | None]:
        attempt = 1
        feedback: str | None = None
        while True:
            payload: dict[str, object] = {
                "learner_id": turn_request.learner_id,
                "message": turn_request.message,
                "attempt": attempt,
            }
            if feedback is not None:
                payload["repair_feedback"] = feedback
            request = AgentRequest(
                session_id=turn_request.session_id,
                turn_id=turn_id,
                task="situation_assessment",
                payload=payload,
                trace_id=trace_id,
            )
            response = await self._invoke_agent(
                builder=builder,
                agent=moderator,
                request=request,
                context=context,
                step_name="moderator_assessment",
                attempt=attempt,
                event_session_id=turn_request.session_id,
            )
            error: AgentError | None
            if response.status == "ok":
                try:
                    return SituationAssessment.model_validate(response.output), None
                except ValidationError as exc:
                    error = AgentError(
                        code=FailureCode.AGENT_SCHEMA_INVALID.value,
                        message=f"Invalid situation assessment: {exc}",
                        retryable=True,
                    )
                    builder.add_step(
                        name="moderator_assessment_schema",
                        kind="validation",
                        status="failed",
                        attempt=attempt,
                        agent_id=moderator.agent_id,
                        agent_version=moderator.version,
                        error_code=error.code,
                        detail="SituationAssessment schema validation failed",
                    )
            else:
                error = response.error or AgentError(
                    code=FailureCode.AGENT_ERROR.value,
                    message="Agent returned no error details",
                )

            decision = self.recovery_policy.plan(error, attempt=attempt, intervention=None)
            builder.add_step(
                name="assessment_recovery",
                kind="recovery",
                status="ok",
                attempt=attempt,
                error_code=error.code,
                detail=f"action={decision.action}; reason={decision.reason}",
            )
            await self._publish(
                EventType.RECOVERY_APPLIED,
                trace_id=trace_id,
                session_id=turn_request.session_id,
                source="orchestration",
                payload={
                    "stage": "assessment",
                    "action": decision.action,
                    "attempt": attempt,
                    "error_code": error.code,
                },
            )
            if decision.action in ("retry", "repair"):
                attempt += 1
                feedback = error.message if decision.action == "repair" else None
                continue
            return None, error

    async def _select_intervention(
        self,
        *,
        builder: TraceBuilder,
        candidate_id: str | None,
        policy_context: PolicyContext,
        trace_id: str,
        session_id: str,
    ) -> _Selection:
        seen_interventions: set[str] = set()
        current_id = candidate_id
        while True:
            decision = self.policy_engine.evaluate(
                policy_context, intervention_id=current_id
            )
            await self._publish(
                EventType.POLICY_EVALUATED,
                trace_id=trace_id,
                session_id=session_id,
                source="orchestration",
                payload={
                    "decision": decision.decision,
                    "intervention_id": decision.intervention_id,
                    "policy_version": decision.policy_version,
                },
            )
            failed_outcomes = [o for o in decision.outcomes if not o.passed and o.blocking]
            builder.add_step(
                name=f"policy_{decision.decision}",
                kind="policy",
                status="ok" if decision.decision in ("allow", "no_intervention") else "failed",
                error_code=failed_outcomes[0].code if failed_outcomes else None,
                detail=(
                    f"decision={decision.decision}; "
                    f"intervention={decision.intervention_id}; "
                    f"rules={','.join(decision.selected_rule_ids) or 'none'}"
                ),
            )
            if decision.decision == "no_intervention":
                return _Selection(kind="no_intervention", decision=decision)
            if decision.decision == "allow":
                assert decision.intervention_id is not None
                try:
                    intervention = self.interventions.get(
                        decision.intervention_id, decision.intervention_version
                    )
                except CatalogValidationError as exc:
                    failure = AgentError(
                        code=FailureCode.POLICY_DENIED.value,
                        message=str(exc),
                        retryable=False,
                    )
                    return _Selection(kind="denied", decision=decision, failure=failure)
                return _Selection(
                    kind="allow", decision=decision, intervention=intervention
                )

            base_id = decision.intervention_id or current_id
            fallback_id: str | None = None
            if base_id is not None:
                if base_id in seen_interventions:
                    fallback_id = None
                else:
                    seen_interventions.add(base_id)
                    try:
                        current = self.interventions.get(
                            base_id,
                            decision.intervention_version
                            if decision.intervention_id is not None
                            else None,
                        )
                    except CatalogValidationError:
                        current = None
                    fallback_id = (
                        current.fallback_intervention_id if current is not None else None
                    )
            if fallback_id is not None and fallback_id not in seen_interventions:
                current_id = fallback_id
                continue

            reasons = [
                f"{o.rule_id}:{o.code or 'failed'}" + (f" ({o.message})" if o.message else "")
                for o in failed_outcomes
            ]
            failure = AgentError(
                code=FailureCode.POLICY_DENIED.value,
                message="Policy denied intervention; " + ("; ".join(reasons) or "no fallback"),
                retryable=False,
                details={"outcomes": [o.model_dump(mode="json") for o in failed_outcomes]},
            )
            return _Selection(kind="denied", decision=decision, failure=failure)

    async def _deliver(
        self,
        *,
        builder: TraceBuilder,
        turn_request: TurnRequest,
        turn_id: str,
        trace_id: str,
        intervention: InterventionDefinition,
        response_text: str,
        validation_report: ResponseValidationReport,
        learner: LearnerState,
        agent: BaseAgent,
        auxiliary_outputs: dict[str, Any] | None = None,
    ) -> TurnResult:
        assistant_turn = InteractionTurn(
            turn_id=new_id("turn"),
            speaker_id=agent.agent_id,
            role="tutor",
            text=response_text,
            metadata={
                "intervention_id": intervention.intervention_id,
                "intervention_version": intervention.version,
                "trace_id": trace_id,
                "validation_report_id": validation_report.report_id,
                "agent_id": agent.agent_id,
                "agent_version": agent.version,
            },
        )
        session = await self.store.append_turn(turn_request.session_id, assistant_turn)
        updated_learner = learner.model_copy(
            update={
                "assistance_history": (*learner.assistance_history, assistant_turn),
                "updated_at": utcnow(),
            }
        )
        await self.store.save_learner(updated_learner)
        builder.add_step(
            name="state_update",
            kind="state",
            status="ok",
            output_hash=canonical_hash(
                {
                    "assistant_turn_id": assistant_turn.turn_id,
                    "intervention_id": intervention.intervention_id,
                }
            ),
            detail=f"turns={len(session.interaction_history)}",
        )
        await self._publish(
            EventType.STATE_UPDATED,
            trace_id=trace_id,
            session_id=turn_request.session_id,
            source="orchestration",
            payload={"turn_id": assistant_turn.turn_id, "role": "tutor"},
        )
        builder.add_step(
            name="delivery",
            kind="delivery",
            status="ok",
            output_hash=canonical_hash({"response_text": response_text}),
            detail=f"intervention={intervention.intervention_id}",
        )
        await self._publish(
            EventType.INTERVENTION_DELIVERED,
            trace_id=trace_id,
            session_id=turn_request.session_id,
            source="orchestration",
            payload={
                "intervention_id": intervention.intervention_id,
                "intervention_version": intervention.version,
                "validation_report_id": validation_report.report_id,
            },
        )
        return TurnResult(
            turn_id=turn_id,
            trace_id=trace_id,
            status="delivered",
            intervention_id=intervention.intervention_id,
            response_text=response_text,
            validation_report_id=validation_report.report_id,
            auxiliary_outputs=dict(auxiliary_outputs or {}),
        )

    async def process_turn(self, turn_request: TurnRequest) -> TurnResult:
        """Execute one complete, isolated, traced turn."""
        turn_id = new_id("turn")
        trace_id = new_id("trace")
        async with self._lock_for(turn_request.session_id):
            try:
                session = await self.store.get_session(turn_request.session_id)
            except StateNotFoundError:
                raise

            builder = self._new_builder(
                trace_id=trace_id,
                session_id=turn_request.session_id,
                turn_id=turn_id,
            )
            await self._publish(
                EventType.TURN_RECEIVED,
                trace_id=trace_id,
                session_id=turn_request.session_id,
                source="orchestration",
                payload={"turn_id": turn_id, "learner_id": turn_request.learner_id},
            )
            learner_turn = InteractionTurn(
                turn_id=turn_id,
                speaker_id=turn_request.learner_id,
                role="learner",
                text=turn_request.message,
                metadata=turn_request.metadata,
            )
            session = await self.store.append_turn(
                turn_request.session_id, learner_turn
            )
            auxiliary_outputs: dict[str, Any] = {}
            learner = await self.store.get_learner(
                turn_request.session_id, turn_request.learner_id
            )
            if learner is None:
                learner = LearnerState(
                    learner_id=turn_request.learner_id,
                    session_id=turn_request.session_id,
                )
            learner = apply_learner_turn_update(
                learner, learner_turn, learner_id=turn_request.learner_id
            )
            await self.store.save_learner(learner)
            group: GroupState | None = await self.store.get_group(
                turn_request.session_id
            )
            builder.add_step(
                name="append_learner_turn",
                kind="state",
                status="ok",
                input_hash=canonical_hash(
                    {"learner_id": turn_request.learner_id, "message": turn_request.message}
                ),
                output_hash=canonical_hash(
                    {
                        "turn_id": turn_id,
                        "observed_response_count": learner.observed_response_count,
                        "observed_uncertainty_count": len(learner.observed_uncertainty),
                    }
                ),
                detail="observed learner turn recorded",
            )
            await self._publish(
                EventType.STATE_UPDATED,
                trace_id=trace_id,
                session_id=turn_request.session_id,
                source="orchestration",
                payload={"turn_id": turn_id, "role": "learner"},
            )

            evidence: tuple[EvidenceItem, ...] = tuple(turn_request.evidence)
            retrieval_summary: dict[str, Any] | None = None
            if self.retriever is not None:
                query = RetrievalQuery(
                    text=turn_request.message,
                    session_id=turn_request.session_id,
                    learner_id=turn_request.learner_id,
                    top_k=self.config.retrieval_top_k,
                    min_relevance=self.config.retrieval_min_relevance,
                )
                query_hash = canonical_hash(
                    {
                        "text": query.text,
                        "top_k": query.top_k,
                        "min_relevance": query.min_relevance,
                        "filters": query.filters,
                    }
                )
                try:
                    retrieval_result = await asyncio.wait_for(
                        self.retriever.retrieve(query),
                        timeout=self.config.retrieval_timeout_s,
                    )
                    if not isinstance(retrieval_result, RetrievalResult):
                        raise TypeError("Retriever returned an invalid result type")
                except Exception as exc:
                    failure = AgentError(
                        code=FailureCode.RETRIEVAL_FAILED.value,
                        message=(
                            "Evidence retrieval failed: "
                            f"{type(exc).__name__}: {exc}"
                        ),
                        retryable=False,
                    )
                    builder.add_step(
                        name="evidence_retrieval",
                        kind="retrieval",
                        status="failed",
                        input_hash=query_hash,
                        error_code=failure.code,
                        detail=f"query_id={query.query_id}; error={type(exc).__name__}",
                    )
                    await self._publish(
                        EventType.RETRIEVAL_FAILED,
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                        source="orchestration",
                        payload={
                            "query_id": query.query_id,
                            "error_code": failure.code,
                            "error_type": type(exc).__name__,
                        },
                    )
                    return await self._finish(
                        builder,
                        outcome_status="failed",
                        result=TurnResult(
                            turn_id=turn_id,
                            trace_id=trace_id,
                            status="failed",
                            failure=failure,
                            auxiliary_outputs=dict(auxiliary_outputs),
                        ),
                    )
                merged: dict[str, EvidenceItem] = {}
                for item in (*turn_request.evidence, *retrieval_result.evidence):
                    merged.setdefault(item.evidence_id, item)
                evidence = tuple(merged.values())
                retrieval_summary = {
                    "query_id": query.query_id,
                    "strategy_name": retrieval_result.strategy_name,
                    "strategy_version": retrieval_result.strategy_version,
                    "retrieval_version": retrieval_result.retrieval_version,
                    "sources_queried": list(retrieval_result.sources_queried),
                    "total_candidates": retrieval_result.total_candidates,
                    "returned_count": retrieval_result.returned_count,
                    "evidence_ids": [
                        item.evidence_id for item in retrieval_result.evidence
                    ],
                }
                auxiliary_outputs["retrieval"] = retrieval_summary
                builder.add_step(
                    name="evidence_retrieval",
                    kind="retrieval",
                    status="ok",
                    input_hash=query_hash,
                    output_hash=canonical_hash(
                        {
                            "evidence_ids": retrieval_summary["evidence_ids"],
                            "strategy": retrieval_result.strategy_name,
                            "strategy_version": retrieval_result.strategy_version,
                            "sources": retrieval_summary["sources_queried"],
                        }
                    ),
                    detail=(
                        f"strategy={retrieval_result.strategy_name}@"
                        f"{retrieval_result.strategy_version}; "
                        f"returned={retrieval_result.returned_count}; "
                        f"candidates={retrieval_result.total_candidates}"
                    ),
                )
                await self._publish(
                    EventType.EVIDENCE_RETRIEVED,
                    trace_id=trace_id,
                    session_id=turn_request.session_id,
                    source="orchestration",
                    payload={
                        "query_id": query.query_id,
                        "returned_count": retrieval_result.returned_count,
                        "total_candidates": retrieval_result.total_candidates,
                        "sources_queried": list(retrieval_result.sources_queried),
                        "strategy_name": retrieval_result.strategy_name,
                        "strategy_version": retrieval_result.strategy_version,
                    },
                )

            metadata: dict[str, Any] = {
                "learner_id": turn_request.learner_id,
                "constraints": turn_request.constraints,
            }
            if retrieval_summary is not None:
                metadata["retrieval"] = retrieval_summary
            context = AgentContext(
                trace_id=trace_id,
                session=session,
                learners={learner.learner_id: learner},
                group=group,
                evidence=evidence,
                metadata=metadata,
            )

            try:
                equity_agent = self._resolve_optional_agent(
                    role=self.config.equity_monitor_role,
                    configured_agent_id=self.config.equity_monitor_agent_id,
                )
            except AMXFLError as exc:
                failure = AgentError(
                    code=getattr(exc, "code", FailureCode.AGENT_ERROR.value),
                    message=str(exc),
                    retryable=False,
                )
                builder.add_step(
                    name="resolve_equity_monitor",
                    kind="state",
                    status="failed",
                    error_code=failure.code,
                    detail=failure.message,
                )
                return await self._finish(
                    builder,
                    outcome_status="failed",
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="failed",
                        failure=failure,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )
            if equity_agent is not None:
                equity_request = AgentRequest(
                    session_id=turn_request.session_id,
                    turn_id=turn_id,
                    task="equity_monitoring",
                    payload={
                        "learner_id": turn_request.learner_id,
                        "message": turn_request.message,
                    },
                    trace_id=trace_id,
                )
                equity_response = await self._invoke_agent(
                    builder=builder,
                    agent=equity_agent,
                    request=equity_request,
                    context=context,
                    step_name="equity_monitoring",
                    attempt=1,
                    event_session_id=turn_request.session_id,
                )
                equity_error: AgentError | None = None
                equity_report: EquityReport | None = None
                if equity_response.status == "ok":
                    try:
                        equity_report = EquityReport.model_validate(
                            equity_response.output
                        )
                    except ValidationError as exc:
                        equity_error = AgentError(
                            code=FailureCode.AGENT_SCHEMA_INVALID.value,
                            message=f"Invalid equity report: {exc}",
                            retryable=False,
                        )
                        builder.add_step(
                            name="equity_report_schema",
                            kind="validation",
                            status="failed",
                            agent_id=equity_agent.agent_id,
                            agent_version=equity_agent.version,
                            error_code=equity_error.code,
                            detail="EquityReport schema validation failed",
                        )
                else:
                    equity_error = equity_response.error or AgentError(
                        code=FailureCode.AGENT_ERROR.value,
                        message="Agent returned no error details",
                    )
                if equity_error is not None:
                    return await self._finish(
                        builder,
                        outcome_status="failed",
                        result=TurnResult(
                            turn_id=turn_id,
                            trace_id=trace_id,
                            status="failed",
                            failure=equity_error,
                            auxiliary_outputs=dict(auxiliary_outputs),
                        ),
                    )
                assert equity_report is not None
                equity_payload = equity_report.model_dump(mode="json")
                auxiliary_outputs["equity_report"] = equity_payload
                metadata["equity_report"] = equity_payload
                if group is not None:
                    group = apply_group_participation_update(
                        group,
                        equity_report.participation_distribution,
                        source=(
                            f"equity_monitor:{equity_response.agent_id}:"
                            f"{equity_report.report_id}"
                        ),
                        method=f"equity_metric:{equity_report.metric_version}",
                    )
                    await self.store.save_group(group)
                    builder.add_step(
                        name="group_equity_state_update",
                        kind="state",
                        status="ok",
                        output_hash=canonical_hash(
                            {
                                "report_id": equity_report.report_id,
                                "distribution": equity_report.participation_distribution,
                            }
                        ),
                        detail=(
                            f"metric_version={equity_report.metric_version}; "
                            f"below_threshold={equity_report.below_threshold}"
                        ),
                    )
                    await self._publish(
                        EventType.STATE_UPDATED,
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                        source="orchestration",
                        payload={
                            "group_id": group.group_id,
                            "metric_version": equity_report.metric_version,
                            "below_threshold": equity_report.below_threshold,
                        },
                    )
                context = context.model_copy(
                    update={"group": group, "metadata": dict(metadata)}
                )

            try:
                moderator = self._resolve_agent(
                    role=self.config.moderator_role,
                    configured_agent_id=self.config.moderator_agent_id,
                )
            except AMXFLError as exc:
                failure = AgentError(
                    code=getattr(exc, "code", FailureCode.AGENT_ERROR.value),
                    message=str(exc),
                    retryable=False,
                )
                builder.add_step(
                    name="resolve_moderator",
                    kind="state",
                    status="failed",
                    error_code=failure.code,
                    detail=failure.message,
                )
                return await self._finish(
                    builder,
                    outcome_status="failed",
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="failed",
                        failure=failure,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )

            assessment, assessment_error = await self._assess(
                builder=builder,
                moderator=moderator,
                turn_request=turn_request,
                turn_id=turn_id,
                trace_id=trace_id,
                context=context,
            )
            if assessment is None:
                assert assessment_error is not None
                return await self._finish(
                    builder,
                    outcome_status="failed",
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="failed",
                        failure=assessment_error,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )

            policy_context = PolicyContext(
                trace_id=trace_id,
                session=session,
                learners=context.learners,
                group=group,
                assessment=assessment,
                evidence=evidence,
                answer_keys=turn_request.answer_keys,
                constraints=turn_request.constraints,
            )
            selection = await self._select_intervention(
                builder=builder,
                candidate_id=assessment.recommended_intervention_id,
                policy_context=policy_context,
                trace_id=trace_id,
                session_id=turn_request.session_id,
            )
            if selection.kind == "no_intervention":
                builder.add_step(
                    name="no_intervention",
                    kind="delivery",
                    status="skipped",
                    detail="assessment indicates no intervention required",
                )
                return await self._finish(
                    builder,
                    outcome_status="no_intervention",
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="no_intervention",
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )
            if selection.kind == "denied":
                assert selection.failure is not None
                return await self._finish(
                    builder,
                    outcome_status="held",
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="held",
                        failure=selection.failure,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )

            assert selection.intervention is not None
            await self._publish(
                EventType.INTERVENTION_SELECTED,
                trace_id=trace_id,
                session_id=turn_request.session_id,
                source="orchestration",
                payload={
                    "intervention_id": selection.intervention.intervention_id,
                    "intervention_version": selection.intervention.version,
                },
            )
            try:
                tutor = self._resolve_agent(
                    role=self.config.tutor_role,
                    configured_agent_id=self.config.tutor_agent_id,
                )
            except AMXFLError as exc:
                failure = AgentError(
                    code=getattr(exc, "code", FailureCode.AGENT_ERROR.value),
                    message=str(exc),
                    retryable=False,
                )
                builder.add_step(
                    name="resolve_tutor",
                    kind="state",
                    status="failed",
                    error_code=failure.code,
                    detail=failure.message,
                )
                return await self._finish(
                    builder,
                    outcome_status="failed",
                    selected_intervention_id=selection.intervention.intervention_id,
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="failed",
                        intervention_id=selection.intervention.intervention_id,
                        failure=failure,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )

            try:
                evaluator_agent = self._resolve_optional_agent(
                    role=self.config.evaluator_role,
                    configured_agent_id=self.config.evaluator_agent_id,
                )
            except AMXFLError as exc:
                failure = AgentError(
                    code=getattr(exc, "code", FailureCode.AGENT_ERROR.value),
                    message=str(exc),
                    retryable=False,
                )
                builder.add_step(
                    name="resolve_pedagogical_evaluator",
                    kind="state",
                    status="failed",
                    error_code=failure.code,
                    detail=failure.message,
                )
                return await self._finish(
                    builder,
                    outcome_status="failed",
                    selected_intervention_id=selection.intervention.intervention_id,
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status="failed",
                        intervention_id=selection.intervention.intervention_id,
                        failure=failure,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )

            current_selection = selection
            intervention = current_selection.intervention
            assert intervention is not None
            decision = current_selection.decision
            attempt = 1
            feedback: str | None = None
            last_validation_report_id: str | None = None

            while True:
                payload: dict[str, object] = {
                    "learner_id": turn_request.learner_id,
                    "message": turn_request.message,
                    "intervention": intervention.model_dump(mode="json"),
                    "assessment": assessment.model_dump(mode="json"),
                    "constraints": decision.constraints,
                    "attempt": attempt,
                }
                if feedback is not None:
                    payload["repair_feedback"] = feedback
                request = AgentRequest(
                    session_id=turn_request.session_id,
                    turn_id=turn_id,
                    task="intervention_response",
                    payload=payload,
                    trace_id=trace_id,
                )
                response = await self._invoke_agent(
                    builder=builder,
                    agent=tutor,
                    request=request,
                    context=context,
                    step_name="tutor_generation",
                    attempt=attempt,
                    event_session_id=turn_request.session_id,
                )
                error: AgentError | None = None
                draft_text: str | None = None
                if response.status == "ok":
                    try:
                        generated = GeneratedResponse.model_validate(response.output)
                        draft_text = generated.response_text
                    except ValidationError as exc:
                        error = AgentError(
                            code=FailureCode.AGENT_SCHEMA_INVALID.value,
                            message=f"Invalid generated response: {exc}",
                            retryable=True,
                        )
                else:
                    error = response.error or AgentError(
                        code=FailureCode.AGENT_ERROR.value,
                        message="Agent returned no error details",
                    )

                validation_report: ResponseValidationReport | None = None
                if error is None and draft_text is not None:
                    validation_request = ResponseValidationRequest(
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                        intervention=intervention,
                        assessment=assessment,
                        draft_text=draft_text,
                        context=context,
                        answer_keys=turn_request.answer_keys,
                        constraints=decision.constraints,
                        attempt=attempt,
                    )
                    validation_report = await self.validator.validate(validation_request)
                    last_validation_report_id = validation_report.report_id
                    builder.add_step(
                        name="response_validation",
                        kind="validation",
                        status="ok" if validation_report.valid else "failed",
                        attempt=attempt,
                        input_hash=canonical_hash({"draft_text": draft_text}),
                        output_hash=canonical_hash(
                            {
                                "valid": validation_report.valid,
                                "verdict": validation_report.verdict,
                                "checks": [
                                    {
                                        "id": c.check_id,
                                        "status": c.status,
                                        "code": c.code,
                                    }
                                    for c in validation_report.checks
                                ],
                            }
                        ),
                        error_code=(
                            None
                            if validation_report.valid
                            else FailureCode.RESPONSE_VALIDATION_FAILED.value
                        ),
                        detail=(
                            f"report={validation_report.report_id}; "
                            f"valid={validation_report.valid}; "
                            f"verdict={validation_report.verdict}"
                        ),
                    )
                    await self._publish(
                        EventType.RESPONSE_VALIDATED,
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                        source="orchestration",
                        payload={
                            "report_id": validation_report.report_id,
                            "valid": validation_report.valid,
                            "verdict": validation_report.verdict,
                            "intervention_id": intervention.intervention_id,
                            "attempt": attempt,
                        },
                    )
                    if validation_report.valid:
                        if evaluator_agent is not None:
                            evaluator_request = AgentRequest(
                                session_id=turn_request.session_id,
                                turn_id=turn_id,
                                task="pedagogical_evaluation",
                                payload={
                                    "learner_id": turn_request.learner_id,
                                    "message": turn_request.message,
                                    "intervention": intervention.model_dump(mode="json"),
                                    "assessment": assessment.model_dump(mode="json"),
                                    "draft_text": draft_text,
                                    "validation": validation_report.model_dump(mode="json"),
                                },
                                trace_id=trace_id,
                            )
                            evaluator_response = await self._invoke_agent(
                                builder=builder,
                                agent=evaluator_agent,
                                request=evaluator_request,
                                context=context,
                                step_name="pedagogical_evaluation",
                                attempt=attempt,
                                event_session_id=turn_request.session_id,
                            )
                            if evaluator_response.status == "ok":
                                try:
                                    evaluation = PedagogicalEvaluation.model_validate(
                                        evaluator_response.output
                                    )
                                except ValidationError as exc:
                                    evaluation_error = AgentError(
                                        code=FailureCode.AGENT_SCHEMA_INVALID.value,
                                        message=(
                                            "Invalid pedagogical evaluation: "
                                            f"{exc}"
                                        ),
                                        retryable=False,
                                    )
                                    auxiliary_outputs["pedagogical_evaluation"] = {
                                        "status": "failed",
                                        "error": evaluation_error.model_dump(
                                            mode="json"
                                        ),
                                    }
                                    builder.add_step(
                                        name="pedagogical_evaluation_schema",
                                        kind="validation",
                                        status="failed",
                                        agent_id=evaluator_agent.agent_id,
                                        agent_version=evaluator_agent.version,
                                        error_code=evaluation_error.code,
                                        detail=(
                                            "PedagogicalEvaluation schema validation "
                                            "failed (advisory)"
                                        ),
                                    )
                                    await self._publish(
                                        EventType.AGENT_FAILED,
                                        trace_id=trace_id,
                                        session_id=turn_request.session_id,
                                        source="orchestration",
                                        payload={
                                            "agent_id": evaluator_agent.agent_id,
                                            "task": "pedagogical_evaluation",
                                            "attempt": attempt,
                                            "error_code": evaluation_error.code,
                                        },
                                    )
                                else:
                                    evaluation_payload = evaluation.model_dump(
                                        mode="json"
                                    )
                                    auxiliary_outputs["pedagogical_evaluation"] = (
                                        evaluation_payload
                                    )
                                    builder.add_step(
                                        name="pedagogical_evaluation_advisory",
                                        kind="validation",
                                        status="ok"
                                        if evaluation.compliant
                                        else "failed",
                                        agent_id=evaluator_agent.agent_id,
                                        agent_version=evaluator_agent.version,
                                        output_hash=canonical_hash(evaluation_payload),
                                        error_code=None
                                        if evaluation.compliant
                                        else "evaluation_noncompliant",
                                        detail=(
                                            "advisory only; deterministic validation "
                                            f"authoritative; compliant={evaluation.compliant}; "
                                            f"flags={','.join(evaluation.flags) or 'none'}"
                                        ),
                                    )
                            else:
                                evaluation_error = evaluator_response.error or AgentError(
                                    code=FailureCode.AGENT_ERROR.value,
                                    message="Agent returned no error details",
                                )
                                auxiliary_outputs["pedagogical_evaluation"] = {
                                    "status": "failed",
                                    "error": evaluation_error.model_dump(mode="json"),
                                }
                        return await self._finish(
                            builder,
                            outcome_status="completed",
                            selected_intervention_id=intervention.intervention_id,
                            validation_report_id=validation_report.report_id,
                            result=await self._deliver(
                                builder=builder,
                                turn_request=turn_request,
                                turn_id=turn_id,
                                trace_id=trace_id,
                                intervention=intervention,
                                response_text=draft_text,
                                validation_report=validation_report,
                                learner=learner,
                                agent=tutor,
                                auxiliary_outputs=auxiliary_outputs,
                            ),
                        )
                    await self._publish(
                        EventType.RESPONSE_REJECTED,
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                        source="orchestration",
                        payload={
                            "report_id": validation_report.report_id,
                            "verdict": validation_report.verdict,
                            "intervention_id": intervention.intervention_id,
                            "attempt": attempt,
                        },
                    )
                    error = AgentError(
                        code=FailureCode.RESPONSE_VALIDATION_FAILED.value,
                        message="; ".join(
                            f"{c.check_id}:{c.code or c.status}"
                            for c in validation_report.checks
                            if c.status in ("failed", "error")
                        )
                        or "Response validation failed",
                        retryable=False,
                    )

                assert error is not None
                verdict = validation_report.verdict if validation_report else None
                recovery = self.recovery_policy.plan(
                    error,
                    attempt=attempt,
                    intervention=intervention,
                    verdict=verdict,
                )
                builder.add_step(
                    name="response_recovery",
                    kind="recovery",
                    status="ok",
                    attempt=attempt,
                    error_code=error.code,
                    detail=f"action={recovery.action}; reason={recovery.reason}",
                )
                await self._publish(
                    EventType.RECOVERY_APPLIED,
                    trace_id=trace_id,
                    session_id=turn_request.session_id,
                    source="orchestration",
                    payload={
                        "stage": "response",
                        "action": recovery.action,
                        "attempt": attempt,
                        "error_code": error.code,
                        "next_intervention_id": recovery.next_intervention_id,
                    },
                )
                if recovery.action in ("retry", "repair"):
                    attempt += 1
                    feedback = error.message
                    continue
                if recovery.action == "fallback":
                    if recovery.next_intervention_id is None:
                        return await self._finish(
                            builder,
                            outcome_status="held",
                            selected_intervention_id=intervention.intervention_id,
                            validation_report_id=last_validation_report_id,
                            result=TurnResult(
                                turn_id=turn_id,
                                trace_id=trace_id,
                                status="held",
                                intervention_id=intervention.intervention_id,
                                validation_report_id=last_validation_report_id,
                                failure=error,
                                auxiliary_outputs=dict(auxiliary_outputs),
                            ),
                        )
                    fallback_selection = await self._select_intervention(
                        builder=builder,
                        candidate_id=recovery.next_intervention_id,
                        policy_context=policy_context,
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                    )
                    if fallback_selection.kind != "allow":
                        fallback_failure = fallback_selection.failure or AgentError(
                            code=FailureCode.POLICY_DENIED.value,
                            message="Policy denied fallback intervention",
                            retryable=False,
                        )
                        return await self._finish(
                            builder,
                            outcome_status="held",
                            selected_intervention_id=intervention.intervention_id,
                            validation_report_id=last_validation_report_id,
                            result=TurnResult(
                                turn_id=turn_id,
                                trace_id=trace_id,
                                status="held",
                                intervention_id=intervention.intervention_id,
                                validation_report_id=last_validation_report_id,
                                failure=fallback_failure,
                                auxiliary_outputs=dict(auxiliary_outputs),
                            ),
                        )
                    assert fallback_selection.intervention is not None
                    current_selection = fallback_selection
                    intervention = fallback_selection.intervention
                    decision = fallback_selection.decision
                    attempt = 1
                    feedback = None
                    await self._publish(
                        EventType.INTERVENTION_SELECTED,
                        trace_id=trace_id,
                        session_id=turn_request.session_id,
                        source="orchestration",
                        payload={
                            "intervention_id": intervention.intervention_id,
                            "intervention_version": intervention.version,
                            "fallback": True,
                        },
                    )
                    continue

                outcome_status: Literal["held", "failed"] = (
                    "held"
                    if error.code == FailureCode.RESPONSE_VALIDATION_FAILED.value
                    else "failed"
                )
                return await self._finish(
                    builder,
                    outcome_status=outcome_status,
                    selected_intervention_id=intervention.intervention_id,
                    validation_report_id=last_validation_report_id,
                    result=TurnResult(
                        turn_id=turn_id,
                        trace_id=trace_id,
                        status=outcome_status,
                        intervention_id=intervention.intervention_id,
                        validation_report_id=last_validation_report_id,
                        failure=error,
                        auxiliary_outputs=dict(auxiliary_outputs),
                    ),
                )


__all__ = ["EngineConfig", "OrchestrationEngine"]
