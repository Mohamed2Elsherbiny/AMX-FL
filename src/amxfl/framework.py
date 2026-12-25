"""Public AMXFL facade and session-scoped processing API."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from amxfl.core.context import TurnRequest, TurnResult
from amxfl.core.contracts import EvidenceItem, new_id
from amxfl.core.events import Event, EventType
from amxfl.core.registry import AgentRegistry
from amxfl.core.state import GroupState, SessionState
from amxfl.governance.models import Principal
from amxfl.governance.service import LearnerDataGovernor
from amxfl.knowledge.retrieval import Retriever
from amxfl.observability.tracing import TraceSink
from amxfl.orchestration.engine import EngineConfig, OrchestrationEngine
from amxfl.orchestration.recovery import RecoveryPolicy
from amxfl.policies.engine import PolicyEngine
from amxfl.policies.interventions import load_default_catalog
from amxfl.validation.validator import CompositeResponseValidator


class AMXFLSession:
    """Conversation handle bound to one session id."""

    def __init__(self, framework: "AMXFL", session_id: str) -> None:
        self._framework = framework
        self.session_id = session_id

    async def process(
        self,
        *,
        learner_id: str,
        message: str,
        metadata: dict[str, Any] | None = None,
        evidence: Sequence[EvidenceItem] = (),
        answer_keys: Sequence[str] = (),
        constraints: dict[str, Any] | None = None,
        principal: Principal | None = None,
        consent_id: str | None = None,
    ) -> TurnResult:
        governor = self._framework.governor
        turn_metadata = dict(metadata or {})
        if governor is not None:
            await governor.authorize_turn(
                principal=principal,
                session_id=self.session_id,
                learner_id=learner_id,
                consent_id=consent_id,
            )
            turn_metadata = await governor.sanitize_metadata_with_audit(
                turn_metadata,
                session_id=self.session_id,
                learner_id=learner_id,
            )
        request = TurnRequest(
            session_id=self.session_id,
            learner_id=learner_id,
            message=message,
            metadata=turn_metadata,
            evidence=tuple(evidence),
            answer_keys=tuple(answer_keys),
            constraints=dict(constraints or {}),
        )
        return await self._framework.engine.process_turn(request)


class AMXFL:
    """Public framework entry point.

    The facade composes deterministic orchestration, policy evaluation,
    validation, state storage, event publication, and trace sinks. Concrete
    agents are supplied through the registry; core never imports them.
    """

    def __init__(
        self,
        *,
        registry: AgentRegistry | None = None,
        policy_engine: PolicyEngine | None = None,
        validator: CompositeResponseValidator | None = None,
        trace_sink: TraceSink | None = None,
        recovery_policy: RecoveryPolicy | None = None,
        config: EngineConfig | None = None,
        retriever: Retriever | None = None,
        governor: LearnerDataGovernor | None = None,
    ) -> None:
        from amxfl.core.store import InMemorySessionStore

        self.registry = registry or AgentRegistry()
        self.policy_engine = policy_engine or PolicyEngine(load_default_catalog())
        self.store = InMemorySessionStore()
        self.governor = governor
        self.engine = OrchestrationEngine(
            registry=self.registry,
            policy_engine=self.policy_engine,
            validator=validator,
            store=self.store,
            trace_sink=trace_sink,
            recovery_policy=recovery_policy,
            config=config,
            retriever=retriever,
        )

    async def create_session(
        self,
        *,
        learning_objective: str,
        environment: str = "collaborative",
        activity: str = "discussion",
        current_question: str | None = None,
        participant_ids: Sequence[str] = (),
        session_id: str | None = None,
    ) -> AMXFLSession:
        sid = session_id or new_id("sess")
        participants = tuple(participant_ids)
        session = SessionState(
            session_id=sid,
            environment=environment,
            learning_objective=learning_objective,
            activity=activity,
            current_question=current_question,
            participant_ids=participants,
        )
        await self.store.create_session(session)
        if participants:
            await self.store.save_group(
                GroupState(
                    group_id=new_id("grp"),
                    session_id=sid,
                    participant_ids=participants,
                )
            )
        await self.engine.event_bus.publish(
            Event(
                type=EventType.SESSION_CREATED,
                session_id=sid,
                source="framework",
                payload={"environment": environment},
            )
        )
        return AMXFLSession(self, sid)

    async def process_turn(self, request: TurnRequest) -> TurnResult:
        """Process a turn directly for an existing session id."""
        return await self.engine.process_turn(request)


__all__ = ["AMXFL", "AMXFLSession"]
